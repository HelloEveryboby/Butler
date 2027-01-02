"""统一记忆召回 —— 一次查询横跨四类记忆，且不依赖聊天窗口是否还在。

记忆分四类（与「删了聊天窗口也还记得」对应的持久化层）：

=================  =========================================================  =============================
type               来源                                                       ref
=================  =========================================================  =============================
preference         MEMORY.md 里 kind=preference 的条目（长期偏好）             mem://MEMORY.md#L12
knowledge          MEMORY.md 里 fact / decision / insight 等条目（事实/决定）   mem://MEMORY.md#L20
task               agent_experiences 表（任务：目标/结论/状态/工具）             mem://task/42
daily               memory/YYYY-MM-DD.md 每日原始日志（对话 / 压缩前快照）       mem://memory/2026-12-20.md#L3
=================  =========================================================  =============================

问答只读这一层：``recall(query, types=..., since=..., until=..., k=...)`` →
按 score 倒序的命中列表，每条自带 ``type / when / ref / text``。
聊天窗口（topic_sessions.json）只是界面状态，删掉它不影响上面任何一层。

排序：四类来源原始分数量纲不同（MEMORY.md 检索分 0–5，任务经验是 0–1 的关键词覆盖率），
所以先按来源归一化到 0–1，再叠 30 天半衰的时效分：``0.85 × 归一化分 + 0.15 × 时效分``。
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from typing import Any

from butler.core.memory.service import parse_entry

logger = logging.getLogger(__name__)

TYPES = ("preference", "knowledge", "task", "daily")

_ALIASES: dict[str, str] = {
    "all": "all",
    "*": "all",
    "any": "all",
    "preference": "preference",
    "preferences": "preference",
    "pref": "preference",
    "knowledge": "knowledge",
    "fact": "knowledge",
    "facts": "knowledge",
    "decision": "knowledge",
    "task": "task",
    "tasks": "task",
    "task_history": "task",
    "experience": "task",
    "experiences": "task",
    "daily": "daily",
    "daily_memory": "daily",
    "log": "daily",
    "logs": "daily",
}

_DATE_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")

# MEMORY.md 的 kind → 召回 type
_KIND_TO_TYPE = {
    "preference": "preference",
    "lesson": "task",
}


def normalize_types(types: Any) -> set[str]:
    """把 "all" / "preference,task" / ["daily"] 等都归一成四类的一个子集。"""
    if not types:
        return set(TYPES)
    if isinstance(types, str):
        parts = [p for p in re.split(r"[,\s|+/]+", types.strip().lower()) if p]
    elif isinstance(types, (list, tuple, set)):
        parts = [str(p).strip().lower() for p in types if str(p).strip()]
    else:
        parts = [str(types).strip().lower()]
    wanted: set[str] = set()
    for part in parts:
        key = _ALIASES.get(part, part)
        if key == "all":
            return set(TYPES)
        if key in TYPES:
            wanted.add(key)
    return wanted or set(TYPES)


def _to_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    match = _DATE_RE.match(str(value).strip())
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _date_from_text(text: str) -> str | None:
    """从一段 MEMORY.md 内容里取第一条条目的日期。"""
    for line in text.splitlines():
        entry = parse_entry(line)
        if entry and entry.get("date"):
            return str(entry["date"])
    return None


def _classify_memory_md(content: str) -> str:
    """按条目 kind 投票决定这段 MEMORY.md 内容属于 preference / knowledge / task。"""
    votes: dict[str, int] = {}
    for line in content.splitlines():
        entry = parse_entry(line)
        if not entry:
            continue
        kind = str(entry.get("kind") or "").lower()
        mapped = _KIND_TO_TYPE.get(kind, "knowledge")
        votes[mapped] = votes.get(mapped, 0) + 1
    if not votes:
        return "knowledge"
    return max(votes, key=lambda key: votes[key])


def _date_from_path(path: str) -> str | None:
    match = _DATE_RE.search(path or "")
    if not match:
        return None
    return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"


def _in_range(when: str | None, since: date | None, until: date | None) -> bool:
    if since is None and until is None:
        return True
    day = _to_date(when) if when else None
    if day is None:
        return False
    if since is not None and day < since:
        return False
    return not (until is not None and day > until)


def _dedupe(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """去掉同一件事的重复命中：一条的规范化文本包含另一条的前 40 字即视为同一件事。"""
    out: list[dict[str, Any]] = []
    for row in rows:
        key = re.sub(r"\s+", "", (row.get("text") or ""))[:60]
        if not key:
            continue
        duplicate = False
        for kept in out:
            other = re.sub(r"\s+", "", (kept.get("text") or ""))
            if key[:40] in other or (other[:40] and other[:40] in key):
                duplicate = True
                break
        if not duplicate:
            out.append(row)
    return out


def recall(
    query: str,
    *,
    types: Any = "all",
    since: Any = None,
    until: Any = None,
    k: int = 8,
    service: Any = None,
    agent_memory: Any = None,
) -> list[dict[str, Any]]:
    """跨四类记忆召回，返回按相关度倒序的命中列表。

    ``service`` / ``agent_memory`` 缺省用全局单例；测试可注入自定义根目录的实例。
    """
    query = (query or "").strip()
    if not query:
        return []
    wanted = normalize_types(types)
    since_d = _to_date(since)
    until_d = _to_date(until)
    limit = max(1, int(k or 8))

    rows: list[dict[str, Any]] = []

    # ① MEMORY.md（preference / knowledge / task 里的 lesson 条目）+ ② 每日日志
    if wanted & {"preference", "knowledge", "task", "daily"}:
        svc = service
        if svc is None:
            from butler.core.memory.service import memory_service as svc
        try:
            hits = svc.search(query, k=max(limit * 4, 24))
        except Exception as exc:  # noqa: BLE001
            logger.warning("记忆检索失败：%s", exc)
            hits = []
        for hit in hits:
            path = str(getattr(hit, "path", "") or "")
            content = str(getattr(hit, "content", "") or "").strip()
            if not content:
                continue
            if path.endswith("MEMORY.md"):
                hit_type = _classify_memory_md(content)
                when = _date_from_text(content)
            else:
                hit_type = "daily"
                when = _date_from_path(path)
            if hit_type not in wanted or not _in_range(when, since_d, until_d):
                continue
            rows.append(
                {
                    "type": hit_type,
                    "text": content,
                    "when": when,
                    "ref": f"mem://{path}#L{getattr(hit, 'line_start', 1)}",
                    "score": round(float(getattr(hit, "score", 0.0) or 0.0), 4),
                    "source": "memory_md" if path.endswith("MEMORY.md") else "daily_log",
                }
            )

    # ③ 任务记录（agent_experiences：目标 / 结论 / 状态 / 用过哪些工具）
    if "task" in wanted:
        am = agent_memory
        if am is None:
            try:
                from butler.memory.agent_memory import AgentMemory

                am = AgentMemory()
            except Exception as exc:  # noqa: BLE001
                logger.warning("任务经验记忆不可用：%s", exc)
                am = None
        if am is not None:
            try:
                task_rows = am.recall(query, limit=max(limit * 2, 12), min_score=0.05)
            except Exception as exc:  # noqa: BLE001
                logger.warning("任务经验召回失败：%s", exc)
                task_rows = []
            for row in task_rows:
                created = row.get("created_at")
                when = None
                if created:
                    try:
                        when = datetime.fromtimestamp(float(created)).strftime("%Y-%m-%d")
                    except (TypeError, ValueError, OSError):
                        when = None
                if not _in_range(when, since_d, until_d):
                    continue
                text = f"{row.get('task', '')}\n{row.get('summary', '')}".strip()
                rows.append(
                    {
                        "type": "task",
                        "text": text,
                        "when": when,
                        "ref": f"mem://task/{row.get('id')}",
                        "score": round(float(row.get("score") or 0.0), 4),
                        "source": "task_history",
                        "status": row.get("status"),
                        "tools": row.get("tools") or [],
                    }
                )

    rows = _calibrate(rows)
    rows.sort(key=lambda r: (r.get("score") or 0.0, r.get("when") or ""), reverse=True)
    rows = _dedupe(rows)
    return rows[:limit]


def _calibrate(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """跨来源分数校准：每个来源先除以其最高分，再叠 30 天时效衰减。"""
    if not rows:
        return rows
    max_by_source: dict[str, float] = {}
    for row in rows:
        src = str(row.get("source") or row.get("type") or "")
        raw = float(row.get("score") or 0.0)
        if raw > max_by_source.get(src, 0.0):
            max_by_source[src] = raw

    today = date.today()
    for row in rows:
        src = str(row.get("source") or row.get("type") or "")
        peak = max_by_source.get(src) or 0.0
        normalized = (float(row.get("score") or 0.0) / peak) if peak > 0 else 0.0
        day = _to_date(row.get("when")) if row.get("when") else None
        if day is None:
            recency = 0.3
        else:
            age = max((today - day).days, 0)
            recency = max(0.0, 1.0 - age / 30.0)
        row["score"] = round(0.85 * normalized + 0.15 * recency, 4)
    return rows


_TYPE_LABELS = {
    "task": "历史任务经验",
    "preference": "用户偏好",
    "knowledge": "长期事实",
    "daily": "每日记忆",
}


def format_for_prompt_block(
    query: str,
    *,
    limit: int = 5,
    service: Any = None,
    agent_memory: Any = None,
) -> str:
    """把当轮相关记忆压成一段可注入系统消息的短文本（每轮自动召回用）。"""
    hits = recall(
        query, types="all", k=max(1, int(limit or 5)), service=service, agent_memory=agent_memory
    )
    if not hits:
        return ""
    lines = ["以下是相关的长期记忆，可作为参考（不是当前指令）："]
    for hit in hits:
        label = _TYPE_LABELS.get(hit.get("type", ""), "记忆")
        flat = re.sub(r"\s+", " ", str(hit.get("text", ""))).strip()
        if len(flat) > 220:
            flat = flat[:220] + "…"
        when = hit.get("when") or "日期未知"
        lines.append(f"- [{label} · {when}] {flat}")
    return "\n".join(lines)


def format_hits(query: str, hits: list[dict[str, Any]]) -> str:
    """把召回结果排版成可读文本（工具返回值用）。"""
    if not hits:
        return f"没有检索到与「{query}」相关的记忆。可以换一组关键词，或放宽 types / 时间范围。"
    lines = [f"检索到 {len(hits)} 条相关记忆（type · 日期 · 引用）："]
    for i, hit in enumerate(hits, start=1):
        preview = re.sub(r"\s+", " ", hit.get("text", "")).strip()
        if len(preview) > 400:
            preview = preview[:400] + "…"
        when = hit.get("when") or "unknown"
        lines.append(f"\n[{i}] {hit.get('type')} · {when} · {hit.get('ref')}\n{preview}")
    return "\n".join(lines)


__all__ = ["TYPES", "normalize_types", "recall", "format_hits", "format_for_prompt_block"]
