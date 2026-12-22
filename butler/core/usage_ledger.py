"""用量账本 —— 把每一次模型调用落盘，供「账单」页与预算判断使用。

为什么单独建账本：``TokenUsage`` 只活在单次运行的内存里，进程一退就没了。
用户想知道的不是「这次跑了多少 token」，而是「这个月我花了多少钱、钱花在哪些事上」，
所以这里按次追加写 SQLite，字段与 ``token_usage.record_response`` 的返回保持一致，
计价口径直接复用 ``compute_cost`` 的结果，不在这里二次计算。

设计约束：
    - 写账本永远不能打断模型调用：所有异常只记日志。
    - 未定价模型记 ``priced=0``，金额留空，而不是记 0 元 —— 0 元会让账单说谎。
    - 一个库文件，一个表，按时间与任务聚合都在 SQL 里做。
"""

from __future__ import annotations

import logging
import os
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from butler.core.constants import DATA_DIR

logger = logging.getLogger("UsageLedger")

_DB_ENV = "BUTLER_USAGE_DB"
_SCHEMA = """
CREATE TABLE IF NOT EXISTS llm_calls (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    at             REAL NOT NULL,
    day            TEXT NOT NULL,
    session_id     TEXT,
    task           TEXT,
    source         TEXT,
    model          TEXT,
    prompt_tokens  INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    cached_tokens  INTEGER NOT NULL DEFAULT 0,
    reasoning_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens   INTEGER NOT NULL DEFAULT 0,
    currency       TEXT,
    cost           REAL,
    priced         INTEGER NOT NULL DEFAULT 0,
    price_source   TEXT
);
CREATE INDEX IF NOT EXISTS idx_llm_calls_at ON llm_calls(at);
CREATE INDEX IF NOT EXISTS idx_llm_calls_day ON llm_calls(day);
"""


def ledger_path() -> Path:
    """账本路径；测试用 ``BUTLER_USAGE_DB`` 指向临时目录。"""
    override = os.getenv(_DB_ENV)
    if override:
        return Path(override)
    return DATA_DIR / "usage" / "ledger.db"


def _connect() -> sqlite3.Connection:
    path = ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)
    conn.commit()


def _local_day(ts: float, tz_name: str) -> str:
    try:
        tz = ZoneInfo(tz_name)
    except Exception:  # pragma: no cover - 时区数据缺失时退回本地时区
        tz = None
    moment = datetime.fromtimestamp(ts, tz) if tz else datetime.fromtimestamp(ts)
    return moment.strftime("%Y-%m-%d")


def record_call(
    detail: dict[str, Any],
    money: dict[str, Any] | None = None,
    *,
    session_id: str | None = None,
    task: str | None = None,
    source: str = "chat",
    tz_name: str = "Asia/Shanghai",
    at: float | None = None,
) -> bool:
    """记一次模型调用。返回是否写入成功；失败只记日志，绝不抛出。"""
    if not detail:
        return False
    try:
        stamp = float(at or time.time())
        money = money or {}
        priced = bool(money.get("priced"))
        cost = float(money.get("total") or 0.0) if priced else None
        prompt = int(detail.get("prompt_tokens") or 0)
        completion = int(detail.get("completion_tokens") or 0)
        conn = _connect()
        try:
            _ensure_schema(conn)
            conn.execute(
                "INSERT INTO llm_calls (at, day, session_id, task, source, model, "
                "prompt_tokens, completion_tokens, cached_tokens, reasoning_tokens, "
                "total_tokens, currency, cost, priced, price_source) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    stamp,
                    _local_day(stamp, tz_name),
                    session_id,
                    (task or "")[:400] or None,
                    source,
                    str(detail.get("model") or "") or None,
                    prompt,
                    completion,
                    int(detail.get("cached_tokens") or 0),
                    int(detail.get("reasoning_tokens") or 0),
                    prompt + completion,
                    money.get("currency") if priced else None,
                    cost,
                    1 if priced else 0,
                    money.get("price_source"),
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return True
    except Exception as exc:  # noqa: BLE001 - 记账失败不能影响对话
        logger.warning("写入用量账本失败: %s", exc)
        return False


def _money_rows(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    buckets: dict[str, float] = {}
    for row in rows:
        currency = row["currency"] or ""
        if not currency:
            continue
        buckets[currency] = round(buckets.get(currency, 0.0) + float(row["cost"] or 0.0), 6)
    return [{"currency": k, "total": v} for k, v in sorted(buckets.items())]


def _period_stats(conn: sqlite3.Connection, where: str, params: tuple[Any, ...]) -> dict[str, Any]:
    row = conn.execute(
        f"SELECT COUNT(*) AS calls, COALESCE(SUM(total_tokens),0) AS tokens, "
        f"COALESCE(SUM(prompt_tokens),0) AS prompt, COALESCE(SUM(completion_tokens),0) AS completion, "
        f"COALESCE(SUM(priced),0) AS priced "
        f"FROM llm_calls WHERE {where}",
        params,
    ).fetchone()
    money = conn.execute(
        f"SELECT currency, COALESCE(SUM(cost),0) AS cost FROM llm_calls "
        f"WHERE {where} AND priced=1 GROUP BY currency",
        params,
    ).fetchall()
    calls = int(row["calls"] or 0)
    priced = int(row["priced"] or 0)
    return {
        "calls": calls,
        "tokens": int(row["tokens"] or 0),
        "prompt_tokens": int(row["prompt"] or 0),
        "completion_tokens": int(row["completion"] or 0),
        "priced_calls": priced,
        "unpriced_calls": calls - priced,
        "cost": _money_rows(money),
    }


def summary(
    *,
    days: int = 14,
    tz_name: str = "Asia/Shanghai",
    now: float | None = None,
) -> dict[str, Any]:
    """账单页需要的全部聚合：今天、本月、按模型、按任务、按天、最近若干条。"""
    stamp = float(now or time.time())
    try:
        tz = ZoneInfo(tz_name)
    except Exception:  # pragma: no cover
        tz = None
    moment = datetime.fromtimestamp(stamp, tz) if tz else datetime.fromtimestamp(stamp)
    today_start = moment.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    month_start = moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
    window_start = today_start - max(1, int(days) - 1) * 86400

    empty = {
        "today": _period_stats_value(),
        "month": _period_stats_value(),
        "by_model": [],
        "by_task": [],
        "by_day": [],
        "recent": [],
        "window_days": int(days),
        "path": str(ledger_path()),
        "empty": True,
    }
    try:
        conn = _connect()
    except Exception as exc:  # noqa: BLE001
        logger.warning("打开用量账本失败: %s", exc)
        return empty

    try:
        _ensure_schema(conn)
        total = conn.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0]
        result: dict[str, Any] = {
            "today": _period_stats(conn, "at >= ?", (today_start,)),
            "month": _period_stats(conn, "at >= ?", (month_start,)),
            "window_days": int(days),
            "path": str(ledger_path()),
            "empty": int(total or 0) == 0,
        }

        model_rows = conn.execute(
            "SELECT model, COUNT(*) AS calls, COALESCE(SUM(total_tokens),0) AS tokens, "
            "COALESCE(SUM(priced),0) AS priced FROM llm_calls "
            "WHERE at >= ? GROUP BY model ORDER BY tokens DESC LIMIT 12",
            (month_start,),
        ).fetchall()
        result["by_model"] = [
            {
                "model": row["model"] or "未标注",
                "calls": int(row["calls"] or 0),
                "tokens": int(row["tokens"] or 0),
                "priced_calls": int(row["priced"] or 0),
                "cost": _money_rows(
                    conn.execute(
                        "SELECT currency, COALESCE(SUM(cost),0) AS cost FROM llm_calls "
                        "WHERE at >= ? AND priced=1 AND IFNULL(model,'')=? GROUP BY currency",
                        (month_start, row["model"] or ""),
                    ).fetchall()
                ),
            }
            for row in model_rows
        ]

        task_rows = conn.execute(
            "SELECT IFNULL(task,'（未命名任务）') AS task_name, COUNT(*) AS calls, "
            "COALESCE(SUM(total_tokens),0) AS tokens FROM llm_calls "
            "WHERE at >= ? GROUP BY task_name ORDER BY tokens DESC LIMIT 12",
            (month_start,),
        ).fetchall()
        result["by_task"] = [
            {
                "task": row["task_name"],
                "calls": int(row["calls"] or 0),
                "tokens": int(row["tokens"] or 0),
                "cost": _money_rows(
                    conn.execute(
                        "SELECT currency, COALESCE(SUM(cost),0) AS cost FROM llm_calls "
                        "WHERE at >= ? AND priced=1 AND IFNULL(task,'（未命名任务）')=? "
                        "GROUP BY currency",
                        (month_start, row["task_name"]),
                    ).fetchall()
                ),
            }
            for row in task_rows
        ]

        day_rows = conn.execute(
            "SELECT day, COUNT(*) AS calls, COALESCE(SUM(total_tokens),0) AS tokens "
            "FROM llm_calls WHERE at >= ? GROUP BY day ORDER BY day ASC",
            (window_start,),
        ).fetchall()
        result["by_day"] = [
            {
                "day": row["day"],
                "calls": int(row["calls"] or 0),
                "tokens": int(row["tokens"] or 0),
                "cost": _money_rows(
                    conn.execute(
                        "SELECT currency, COALESCE(SUM(cost),0) AS cost FROM llm_calls "
                        "WHERE day=? AND priced=1 GROUP BY currency",
                        (row["day"],),
                    ).fetchall()
                ),
            }
            for row in day_rows
        ]

        recent = conn.execute(
            "SELECT at, model, task, total_tokens, currency, cost, priced FROM llm_calls "
            "ORDER BY id DESC LIMIT 20"
        ).fetchall()
        result["recent"] = [
            {
                "at": float(row["at"]),
                "model": row["model"] or "未标注",
                "task": row["task"] or "",
                "tokens": int(row["total_tokens"] or 0),
                "cost": (
                    {"currency": row["currency"], "total": float(row["cost"] or 0.0)}
                    if row["priced"]
                    else None
                ),
            }
            for row in recent
        ]
        return result
    except Exception as exc:  # noqa: BLE001
        logger.warning("汇总用量账本失败: %s", exc)
        return empty
    finally:
        conn.close()


def _period_stats_value() -> dict[str, Any]:
    return {
        "calls": 0,
        "tokens": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "priced_calls": 0,
        "unpriced_calls": 0,
        "cost": [],
    }


def day_cost(day: str | None = None, *, tz_name: str = "Asia/Shanghai") -> list[dict[str, Any]]:
    """某一天的金额（默认今天），给「今日」页用。"""
    stamp = time.time()
    target = day or _local_day(stamp, tz_name)
    try:
        conn = _connect()
        try:
            _ensure_schema(conn)
            rows = conn.execute(
                "SELECT currency, COALESCE(SUM(cost),0) AS cost FROM llm_calls "
                "WHERE day=? AND priced=1 GROUP BY currency",
                (target,),
            ).fetchall()
            return _money_rows(rows)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return []
