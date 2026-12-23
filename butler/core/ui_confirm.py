"""待确认动作队列 —— 把「需要人点头」的动作变成一张能被页面读到的卡片。

原来 headless 模式下，权限确认只有两种结果：``auto_confirm`` 直接放行，或者直接拒绝。
网页端需要一个中间态：拦住、记下来、等人点、超时算拒绝。这个模块就是那个中间态。

行为约定（都是有意为之）：
    - 超时一律按「不同意」处理，宁可少做，不可擅自做。
    - 记录落 SQLite，页面刷新、换设备都能看到还没处理的那几张卡。
    - 进程重启后，旧卡片标记为 expired，不会出现「点了没反应」的幽灵卡。
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from butler.core.constants import DATA_DIR

logger = logging.getLogger("UIConfirm")

_DB_ENV = "BUTLER_UI_DB"
_STATUS_PENDING = "pending"
_STATUS_APPROVED = "approved"
_STATUS_DENIED = "denied"
_STATUS_EXPIRED = "expired"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS pending_actions (
    id          TEXT PRIMARY KEY,
    created_at  REAL NOT NULL,
    tool        TEXT NOT NULL,
    arguments   TEXT,
    summary     TEXT,
    session_id  TEXT,
    job_id      TEXT,
    status      TEXT NOT NULL,
    decided_at  REAL,
    note        TEXT
);
CREATE INDEX IF NOT EXISTS idx_pending_status ON pending_actions(status, created_at);
"""

_lock = threading.RLock()
_waiters: dict[str, threading.Event] = {}
_results: dict[str, tuple[bool, str]] = {}


def db_path() -> Path:
    override = os.getenv(_DB_ENV)
    return Path(override) if override else DATA_DIR / "ui" / "pending.db"


def _connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def summarize(tool: str, arguments: dict[str, Any] | None) -> str:
    """给卡片写一句人话：这个动作要发生什么。"""
    args = arguments or {}
    lowered = tool.lower()
    if lowered in ("bash", "shell", "powershell", "cmd", "terminal"):
        return f"执行命令：{str(args.get('command') or '')[:200]}"
    if lowered in ("write", "edit", "multi_edit", "create_file"):
        return f"改写文件：{str(args.get('path') or args.get('file_path') or '')}"
    if lowered in ("delete", "remove", "rm"):
        return f"删除：{str(args.get('path') or args.get('target') or '')}"
    for key in ("to", "recipient", "email"):
        if args.get(key):
            subject = str(args.get("subject") or "").strip()
            return f"发送给 {args[key]}" + (f"：{subject}" if subject else "")
    if args.get("url"):
        return f"访问 {str(args['url'])[:160]}"
    preview = json.dumps(args, ensure_ascii=False)[:160] if args else ""
    return f"调用 {tool} {preview}".strip()


_READ_TOOLS = {"read", "glob", "grep", "ls", "list_dir", "web_search", "fetch", "read_url"}
_WRITE_TOOLS = {"write", "edit", "multi_edit", "create_file", "append_file", "patch"}
_DELETE_TOOLS = {"delete", "remove", "rm", "move", "rename"}
_EXEC_TOOLS = {"bash", "shell", "cmd", "powershell", "terminal", "run_command", "python"}
_NET_TOOLS = {"http_request", "http_get", "http_post", "browse", "open_url", "browser", "web_fetch"}
_SPEND_WORDS = (
    "支付",
    "付款",
    "下单",
    "购买",
    "充值",
    "续费",
    "pay",
    "purchase",
    "checkout",
    "buy",
)


def risk_of(tool: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """给卡片标一个用户能懂的「这一步会带来什么后果」。

    不是安全评级，是让点「允许」的人知道自己在同意什么：
    碰文件、跑命令、联网、花钱，四种后果分得很开。
    """
    name = (tool or "").strip().lower()
    args = arguments or {}
    command = str(args.get("command") or args.get("cmd") or "")
    haystack = (
        name
        + " "
        + " ".join(str(value) for value in args.values() if isinstance(value, (str, int, float)))
    ).lower()

    if name in _EXEC_TOOLS:
        danger = any(
            word in command
            for word in ("rm ", "rm -", "sudo", "> /dev/", "curl | sh", "mkfs", "dd if=")
        )
        return {
            "risk": "exec",
            "risk_label": "会执行本机命令",
            "why": "命令在本机实际运行，可能改动系统。"
            + ("这条命令包含高危写法，建议先看全文。" if danger else ""),
        }
    if name in _DELETE_TOOLS:
        return {
            "risk": "delete",
            "risk_label": "会删除或移动文件",
            "why": "文件可能找不回来；有检查点时可以从「活动」里撤回。",
        }
    if name in _WRITE_TOOLS:
        path = str(args.get("path") or args.get("file_path") or "")
        return {
            "risk": "write",
            "risk_label": "会改写文件",
            "why": f"目标：{path}。" if path else "会写入磁盘；改动会进检查点，能撤回。",
        }
    if name in _NET_TOOLS or args.get("url"):
        return {
            "risk": "network",
            "risk_label": "会联网",
            "why": "会向外部地址发出请求，内容可能离开这台机器。",
        }
    if name in _READ_TOOLS:
        return {"risk": "read", "risk_label": "只读", "why": "只是读取，不改动任何东西。"}
    if any(word in haystack.lower() for word in _SPEND_WORDS):
        return {
            "risk": "spend",
            "risk_label": "涉及花钱",
            "why": "这一步可能产生实际费用，确认金额后再放行。",
        }
    return {"risk": "other", "risk_label": "会调用工具", "why": f"调用 {tool}，参数见下方。"}


def request(
    tool: str,
    arguments: dict[str, Any] | None,
    *,
    session_id: str | None = None,
    job_id: str | None = None,
    timeout_s: float = 120.0,
) -> bool:
    """登记一张卡片并阻塞等待结果；超时返回 False。"""
    action_id = f"pa_{uuid.uuid4().hex[:10]}"
    summary = summarize(tool, arguments)
    event = threading.Event()

    try:
        conn = _connect()
        try:
            conn.execute(
                "INSERT INTO pending_actions (id, created_at, tool, arguments, summary, "
                "session_id, job_id, status) VALUES (?,?,?,?,?,?,?,?)",
                (
                    action_id,
                    time.time(),
                    tool,
                    json.dumps(arguments or {}, ensure_ascii=False)[:4000],
                    summary,
                    session_id,
                    job_id,
                    _STATUS_PENDING,
                ),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001 - 账本坏了也不能把确认流程搞崩
        logger.warning("登记待确认动作失败: %s", exc)

    with _lock:
        _waiters[action_id] = event

    approved = False
    note = ""
    try:
        # 每 0.5 秒醒一次，前端点了就立刻返回，不用等满超时
        deadline = time.time() + max(1.0, float(timeout_s))
        while time.time() < deadline:
            if event.wait(timeout=0.5):
                with _lock:
                    approved, note = _results.get(action_id, (False, ""))
                break
        else:
            note = "超时未确认，按不同意处理"
    finally:
        with _lock:
            _waiters.pop(action_id, None)
            _results.pop(action_id, None)

    _finalize_if_pending(action_id, approved, note or ("已同意" if approved else "未同意"))
    return approved


def decide(action_id: str, approved: bool, note: str = "") -> dict[str, Any]:
    """页面点「允许」或「拒绝」。返回更新后的卡片。"""
    status = _STATUS_APPROVED if approved else _STATUS_DENIED
    updated = _update(action_id, status, note or ("已允许" if approved else "已拒绝"))
    if updated is None:
        return {"success": False, "error": "动作不存在或已处理", "code": "not_found"}
    with _lock:
        _results[action_id] = (bool(approved), note)
        event = _waiters.get(action_id)
    if event is not None:
        event.set()
    return {"success": True, "action": updated}


def _update(action_id: str, status: str, note: str) -> dict[str, Any] | None:
    try:
        conn = _connect()
        try:
            cursor = conn.execute(
                "UPDATE pending_actions SET status=?, decided_at=?, note=? WHERE id=? AND status=?",
                (status, time.time(), note[:400], action_id, _STATUS_PENDING),
            )
            conn.commit()
            if cursor.rowcount == 0:
                row = conn.execute(
                    "SELECT * FROM pending_actions WHERE id=?", (action_id,)
                ).fetchone()
                return dict(row) if row else None
            row = conn.execute("SELECT * FROM pending_actions WHERE id=?", (action_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("更新待确认动作失败: %s", exc)
        return None


def _finalize_if_pending(action_id: str, approved: bool, note: str) -> None:
    status = _STATUS_APPROVED if approved else _STATUS_DENIED
    try:
        conn = _connect()
        try:
            conn.execute(
                "UPDATE pending_actions SET status=?, decided_at=?, note=? WHERE id=? AND status=?",
                (status, time.time(), note[:400], action_id, _STATUS_PENDING),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).debug("exception ignored", exc_info=True)


def list_open(*, max_age_s: float = 900.0, limit: int = 20) -> list[dict[str, Any]]:
    """还没处理的卡片；顺带把放了很久的清成过期。"""
    expire_stale(max_age_s=max_age_s)
    try:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT * FROM pending_actions WHERE status=? ORDER BY created_at DESC LIMIT ?",
                (_STATUS_PENDING, max(1, limit)),
            ).fetchall()
            return [_view(row) for row in rows]
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return []


def recent(limit: int = 20) -> list[dict[str, Any]]:
    try:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT * FROM pending_actions ORDER BY created_at DESC LIMIT ?",
                (max(1, limit),),
            ).fetchall()
            return [_view(row) for row in rows]
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return []


def get(action_id: str) -> dict[str, Any] | None:
    try:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM pending_actions WHERE id=?", (action_id,)).fetchone()
            return _view(row) if row else None
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return None


def expire_stale(*, max_age_s: float = 900.0) -> int:
    """超过时限还没处理的卡片标记过期，避免页面挂着永远点不动的卡。"""
    cutoff = time.time() - max(60.0, float(max_age_s))
    try:
        conn = _connect()
        try:
            cursor = conn.execute(
                "UPDATE pending_actions SET status=?, decided_at=?, note=? "
                "WHERE status=? AND created_at < ?",
                (_STATUS_EXPIRED, time.time(), "超时未处理", _STATUS_PENDING, cutoff),
            )
            conn.commit()
            return cursor.rowcount or 0
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return 0


def _view(row: sqlite3.Row) -> dict[str, Any]:
    try:
        args = json.loads(row["arguments"] or "{}")
    except Exception:  # noqa: BLE001
        args = {}
    risk = risk_of(row["tool"], args)
    return {
        "id": row["id"],
        "created_at": float(row["created_at"] or 0),
        "tool": row["tool"],
        "arguments": args,
        **risk,
        "summary": row["summary"] or "",
        "session_id": row["session_id"],
        "job_id": row["job_id"],
        "status": row["status"],
        "decided_at": row["decided_at"],
        "note": row["note"] or "",
    }
