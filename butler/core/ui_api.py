"""网页面板的接口层 —— ``/api/features/ui/{action}`` 的唯一实现。

页面只有五个：今日、对话、活动、记忆、账单。这里的原则是**不新造数据**：
    - 今日：今天的定时任务运行、对话作业、待确认动作、下一次要跑什么
    - 活动：检查点里每一轮改了哪些文件 + 运行记录 + 对话作业 + 确认卡
    - 记忆：``agent_experiences`` 表 + ``MEMORY.md`` 摘录
    - 账单：``usage_ledger`` 里逐次调用的汇总
    - 对话：``ui_chat`` 的后台作业

所有动作都返回 ``{"success": bool, ...}``，失败带 ``code`` 与 ``error``，
前端只认这两种形状，不需要猜。
"""

from __future__ import annotations

import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from butler.core.ui_settings import config_get as _config_get

logger = logging.getLogger("UIAPI")

UI_ACTIONS = (
    "bootstrap",
    "onboarding",
    "settings/llm",
    "settings/llm/save",
    "settings/llm/clear",
    "today",
    "activity",
    "activity/diff",
    "activity/rewind",
    "memory/list",
    "memory/delete",
    "memory/export",
    "billing",
    "chat/start",
    "chat/poll",
    "chat/stop",
    "chat/history",
    "approvals/list",
    "approvals/respond",
    "software/list",
    "software/plan",
    "software/apply",
    "software/quarantine",
    "software/restore",
    "software/purge",
)

DEFAULT_TZ = "Asia/Shanghai"

_EXAMPLES: list[dict[str, str]] = [
    {
        "title": "整理下载文件夹",
        "text": "把下载文件夹里最近 7 天的文件按类型分好，先给我一份清单和将要移动的目的地，我确认后再动。",
        "why": "会写文件，先看清单再放行",
    },
    {
        "title": "合同里的付款节点",
        "text": "把这个 PDF 里的付款节点、金额和期限挑出来，做成一张表。",
        "why": "只读，不会改动原文件",
    },
    {
        "title": "会议录音变待办",
        "text": "把这段录音转成文字，抽出谁在什么时候要做什么，写成待办清单。",
        "why": "本地转写，音频不出机器",
    },
    {
        "title": "这个月花了多少",
        "text": "看看这个月我在模型上花了多少钱，哪些任务最费。",
        "why": "读账单，不产生额外调用",
    },
    {
        "title": "截图批量改名",
        "text": "把桌面上的截图按拍摄日期重命名，原来的名字记到一张对照表里。",
        "why": "改名可撤回，改动有检查点",
    },
    {
        "title": "明早提醒我带证件",
        "text": "明天早上 8 点提醒我带身份证，出门前发一次。",
        "why": "建一个定时任务，到点才跑",
    },
]


# ── 小工具 ──────────────────────────────────────────────────────────


def _tz(name: str | None = None) -> ZoneInfo:
    try:
        return ZoneInfo(name or str(_config_get("ui.timezone", DEFAULT_TZ)))
    except Exception:  # pragma: no cover
        return ZoneInfo(DEFAULT_TZ)


def _day_start(now: float, tz_name: str | None = None) -> float:
    tz = _tz(tz_name)
    moment = datetime.fromtimestamp(now, tz)
    return moment.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def _fmt(ts: float | None, tz_name: str | None = None) -> str | None:
    if not ts:
        return None
    return datetime.fromtimestamp(float(ts), _tz(tz_name)).strftime("%m-%d %H:%M")


def _ok(**payload: Any) -> dict[str, Any]:
    return {"success": True, **payload}


def _fail(code: str, error: str) -> dict[str, Any]:
    return {"success": False, "code": code, "error": error}


def _clip(text: str | None, limit: int = 400) -> str:
    value = (text or "").strip()
    return value if len(value) <= limit else value[:limit] + "…"


def _version() -> str:
    try:
        from butler import __version__ as version

        return str(version)
    except Exception:  # noqa: BLE001
        return "unknown"


def _llm_status() -> dict[str, Any]:
    """判断当前有没有可用的模型配置；不在这里真发一次请求。"""
    from butler.core import ui_settings

    status = ui_settings.llm_status()
    return {
        "configured": bool(status.get("configured")),
        "sources": list(status.get("sources") or []),
        "model": str(status.get("model") or "未指定（按配置默认）"),
        "provider": status.get("provider"),
        "provider_label": status.get("provider_label"),
        "key_env": status.get("key_env"),
        "key_hint": status.get("key_hint"),
        "providers": status.get("providers") or [],
        "env_file": status.get("env_file"),
    }


# ── 定时任务读取 ────────────────────────────────────────────────────


def _schedule_snapshot(since: float, limit: int = 60) -> dict[str, Any]:
    """一次把任务与运行记录读出来，避免每个页面各查一遍。"""
    try:
        from butler.core.cron import get_store

        store = get_store()
        tasks = store.list_tasks()
        runs = store.runs_since(since, limit=limit)
        return {"store": store, "tasks": tasks, "runs": runs}
    except Exception as exc:  # noqa: BLE001
        logger.warning("读取定时任务失败: %s", exc)
        return {"store": None, "tasks": [], "runs": [], "error": str(exc)}


def _run_item(run: Any) -> dict[str, Any]:
    return {
        "kind": "run",
        "ref": run.id,
        "title": run.task_name or run.task_id,
        "at": float(run.started_at or 0),
        "at_local": _fmt(run.started_at),
        "status": run.status,
        "trigger": run.trigger,
        "detail": _clip(run.output or run.error or ""),
        "evidence": list(run.evidence or []),
        "task_id": run.task_id,
        "duration_ms": run.duration_ms,
    }


def _job_item(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "chat",
        "ref": job.get("job_id"),
        "title": _clip(job.get("text"), 60),
        "at": float(job.get("started_at") or 0),
        "at_local": _fmt(job.get("started_at")),
        "status": job.get("status"),
        "detail": _clip(job.get("result") or job.get("error") or ""),
        "evidence": [],
    }


def _turn_item(turn: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "edit",
        "ref": str(turn.get("turn")),
        "title": f"第 {turn.get('turn')} 轮改了 {turn.get('files')} 个文件",
        "at": 0.0,
        "at_local": turn.get("at"),
        "status": "done",
        "detail": "、".join(str(p).split("/")[-1] for p in (turn.get("paths") or [])[:6]),
        "evidence": [],
        "paths": turn.get("paths") or [],
    }


def _approval_item(action: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "approval",
        "ref": action.get("id"),
        "title": _clip(action.get("summary") or action.get("tool"), 80),
        "at": float(action.get("created_at") or 0),
        "at_local": _fmt(action.get("created_at")),
        "status": action.get("status"),
        "detail": action.get("why") or action.get("tool") or "",
        "evidence": [],
        "tool": action.get("tool"),
        "risk": action.get("risk"),
        "risk_label": action.get("risk_label"),
        "why": action.get("why"),
        "arguments": action.get("arguments") or {},
    }


# ── 今日 ────────────────────────────────────────────────────────────


def _today() -> dict[str, Any]:
    from butler.core import ui_chat, ui_confirm, usage_ledger

    now = time.time()
    day_start = _day_start(now)
    snapshot = _schedule_snapshot(day_start, limit=80)
    runs = snapshot.get("runs") or []
    tasks = snapshot.get("tasks") or []

    done: list[dict[str, Any]] = []
    waiting: list[dict[str, Any]] = []
    active: list[dict[str, Any]] = []

    for run in runs:
        item = _run_item(run)
        if run.status == "needs_confirmation":
            waiting.append(item)
        elif run.status in ("running", "deferred"):
            active.append(item)
        elif run.status in ("done", "failed", "timeout"):
            done.append(item)

    for job in ui_chat.recent(20):
        if float(job.get("started_at") or 0) < day_start:
            continue
        item = _job_item(job)
        if job.get("status") in ("running", "waiting_confirm"):
            active.append(item)
        elif job.get("status") in ("done", "failed", "stopped"):
            # 失败和中断也算「有结果」，否则用户只看到它消失了
            done.append(item)

    for action in ui_confirm.list_open():
        waiting.append(_approval_item(action))

    upcoming = []
    for task in tasks:
        if getattr(task, "deleted", False) or not getattr(task, "enabled", True):
            continue
        next_run = getattr(task, "next_run", None)
        if not next_run:
            continue
        upcoming.append(
            {
                "task_id": task.id,
                "name": task.name,
                "at": float(next_run),
                "at_local": _fmt(next_run, getattr(task, "timezone", None)),
                "plan": _clip((task.summary().get("plan") or ""), 80),
                "last_status": getattr(task, "last_status", None),
            }
        )
    upcoming.sort(key=lambda item: item["at"])

    done.sort(key=lambda item: item["at"], reverse=True)
    waiting.sort(key=lambda item: item["at"], reverse=True)
    active.sort(key=lambda item: item["at"], reverse=True)

    ledger = usage_ledger.summary(days=1)
    today_cost = ledger.get("today") or {}

    return _ok(
        date=datetime.fromtimestamp(now, _tz()).strftime("%Y-%m-%d"),
        weekday="一二三四五六日"[datetime.fromtimestamp(now, _tz()).weekday()],
        done=done[:12],
        waiting=waiting[:12],
        active=active[:6],
        next=upcoming[:3],
        cost={
            "today": today_cost.get("cost") or [],
            "calls": today_cost.get("calls") or 0,
            "tokens": today_cost.get("tokens") or 0,
            "month": (ledger.get("month") or {}).get("cost") or [],
            "unpriced_calls": today_cost.get("unpriced_calls") or 0,
        },
        counts={
            "done": sum(1 for item in done if item.get("status") == "done"),
            "failed": sum(1 for item in done if item.get("status") != "done"),
            "waiting": len(waiting),
            "active": len(active),
            "next": len(upcoming),
        },
        empty=not (done or waiting or active),
        schedule_error=snapshot.get("error"),
    )


# ── 活动 ────────────────────────────────────────────────────────────


def _activity(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core import ui_chat, ui_confirm
    from butler.core.agent_runtime.checkpoints import get_checkpoint_store

    limit = max(5, min(int(payload.get("limit") or 40), 200))
    window_days = max(1, min(int(payload.get("days") or 7), 90))
    since = time.time() - window_days * 86400

    snapshot = _schedule_snapshot(since, limit=limit)
    runs = [_run_item(run) for run in (snapshot.get("runs") or [])]
    jobs = [
        _job_item(job)
        for job in ui_chat.recent(limit)
        if float(job.get("started_at") or 0) >= since
    ]
    approvals = [_approval_item(item) for item in ui_confirm.recent(limit)]

    turns: list[dict[str, Any]] = []
    turn_source: list[dict[str, Any]] = []
    try:
        store = get_checkpoint_store()
        turn_source = store.turns(limit=min(limit, 40))
        turns = [_turn_item(turn) for turn in turn_source]
    except Exception as exc:  # noqa: BLE001
        logger.warning("读取检查点失败: %s", exc)

    # 活动流按时间倒序；检查点只带 HH:MM:SS，没有日期，放在列表末尾单独成块
    merged = sorted(
        [item for item in runs + jobs + approvals if item.get("at")],
        key=lambda item: item["at"],
        reverse=True,
    )[:limit]

    return _ok(
        items=merged,
        runs=runs[:limit],
        jobs=jobs[:limit],
        approvals=approvals[:10],
        turns=turns,
        turn_count=len(turns),
        window_days=window_days,
        empty=not (merged or turns),
    )


def _activity_diff(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core.agent_runtime.checkpoints import get_checkpoint_store

    turn = payload.get("turn")
    path = payload.get("path")
    try:
        turn_no = int(turn) if turn is not None and str(turn) != "" else None
    except (TypeError, ValueError):
        return _fail("bad_turn", "turn 必须是数字")
    session_id = str(payload.get("session_id") or "") or None
    try:
        diff = get_checkpoint_store().diff(
            turn=turn_no, path=str(path) if path else None, session_id=session_id
        )
    except Exception as exc:  # noqa: BLE001
        return _fail("diff_failed", f"{type(exc).__name__}: {exc}")
    return _ok(turn=turn_no, path=path, session_id=session_id, diff=diff)


def _activity_rewind(payload: dict[str, Any]) -> dict[str, Any]:
    """撤回某一轮的文件改动。没有 ``confirm: true`` 时只返回将受影响的文件。"""
    from butler.core.agent_runtime.checkpoints import get_checkpoint_store

    turn = payload.get("turn")
    try:
        turn_no = int(turn)
    except (TypeError, ValueError):
        return _fail("bad_turn", "turn 必须是数字")

    session_id = str(payload.get("session_id") or "") or None
    store = get_checkpoint_store()
    try:
        edits = store.list_edits(turn=turn_no, limit=100, session_id=session_id)
    except Exception as exc:  # noqa: BLE001
        return _fail("list_failed", f"{type(exc).__name__}: {exc}")

    paths = sorted({record.path for record in edits})
    if not paths:
        return _fail("nothing_to_rewind", "这一轮没有可撤回的文件改动")

    if not bool(payload.get("confirm")):
        return _ok(preview=True, turn=turn_no, paths=paths, count=len(paths))

    try:
        touched = store.rewind(turn=turn_no, session_id=session_id)
    except Exception as exc:  # noqa: BLE001
        return _fail("rewind_failed", f"{type(exc).__name__}: {exc}")
    return _ok(preview=False, turn=turn_no, touched=touched, count=len(touched))


# ── 记忆 ────────────────────────────────────────────────────────────


def _memory() -> Any:
    from butler.core.agent_memory import AgentMemory
    from butler.core.constants import BUTLER_MEMORY_DIR

    return AgentMemory(), BUTLER_MEMORY_DIR


def _memory_excerpt(root: Path, lines: int = 40) -> str:
    path = root / "MEMORY.md"
    try:
        if not path.exists():
            return ""
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(content[-lines:])
    except Exception:  # noqa: BLE001
        return ""


def _memory_list(payload: dict[str, Any]) -> dict[str, Any]:
    memory, root = _memory()
    query = str(payload.get("query") or "")
    limit = max(1, min(int(payload.get("limit") or 80), 500))
    items = memory.items(query=query, limit=limit)
    stats = memory.stats()
    return _ok(
        items=items,
        stats=stats,
        query=query,
        markdown_excerpt=_memory_excerpt(root),
        memory_dir=str(root),
        empty=not items,
    )


def _memory_delete(payload: dict[str, Any]) -> dict[str, Any]:
    raw = payload.get("id")
    try:
        item_id = int(raw)
    except (TypeError, ValueError):
        return _fail("bad_id", "id 必须是数字")
    memory, _ = _memory()
    if not memory.forget(item_id):
        return _fail("not_found", "没有这条记忆，或已经删过")
    return _ok(id=item_id, deleted=True)


def _memory_export() -> dict[str, Any]:
    memory, root = _memory()
    items = memory.items(limit=500)
    lines = ["# Butler 记住的事", "", f"导出时间：{_fmt(time.time())}", ""]
    if items:
        lines.append("## 任务经验")
        lines.append("")
        for item in items:
            when = _fmt(item.get("created_at"))
            tools = " · ".join(item.get("tools") or [])
            lines.append(f"- **{item['task']}**（{when}，{item.get('status') or '未知'}）")
            lines.append(f"  - {item['summary']}")
            if tools:
                lines.append(f"  - 用过：{tools}")
        lines.append("")
    excerpt = _memory_excerpt(root, lines=400)
    if excerpt:
        lines.append("## MEMORY.md 摘录")
        lines.append("")
        lines.append(excerpt)
    markdown = "\n".join(lines)
    stamp = datetime.now(_tz()).strftime("%Y%m%d-%H%M")
    return _ok(markdown=markdown, filename=f"butler-memory-{stamp}.md", count=len(items))


# ── 账单 ────────────────────────────────────────────────────────────


def _billing(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core import usage_ledger

    days = max(7, min(int(payload.get("days") or 14), 90))
    data = usage_ledger.summary(days=days)
    data.update(
        {
            "success": True,
            "budget": {
                "max_cost": float(_config_get("agent.max_cost", 0) or 0),
                "max_tokens": int(_config_get("agent.max_tokens", 0) or 0),
                "model": str(_config_get("agent.model", "") or ""),
            },
            "hint": (
                "还没有调用记录。跑一次对话或一个定时任务后，这里会出现逐次的 token 与金额。"
                if data.get("empty")
                else ""
            ),
        }
    )
    return data


# ── 对话 ────────────────────────────────────────────────────────────


def _chat_start(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core import ui_chat

    text = str(payload.get("text") or payload.get("prompt") or "").strip()
    if not text:
        return _fail("empty", "先说要做的事")
    timeout = float(_config_get("ui.confirm_timeout_seconds", 120) or 120)
    return ui_chat.start(
        text,
        session_id=str(payload.get("session_id") or "") or None,
        role=str(payload.get("role") or "supervisor"),
        confirm_timeout_s=max(10.0, timeout),
    )


def _chat_poll(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core import ui_chat

    job_id = str(payload.get("job_id") or "").strip()
    if not job_id:
        return _fail("bad_request", "缺少 job_id")
    return ui_chat.poll(job_id)


def _chat_stop(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core import ui_chat, ui_confirm

    job_id = str(payload.get("job_id") or "").strip()
    if not job_id:
        return _fail("bad_request", "缺少 job_id")
    for action in ui_confirm.list_open():
        if action.get("job_id") == job_id:
            ui_confirm.decide(action["id"], False, "用户中止了这次任务")
    return ui_chat.stop(job_id)


def _chat_history(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core import ui_chat

    limit = max(1, min(int(payload.get("limit") or 10), 30))
    return _ok(jobs=ui_chat.recent(limit))


# ── 设置与上手清单 ──────────────────────────────────────────────────


def _settings_llm() -> dict[str, Any]:
    from butler.core import ui_settings

    return _ok(status=ui_settings.llm_status(), checklist=ui_settings.checklist())


def _settings_llm_save(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core import ui_settings

    result = ui_settings.save_llm(payload)
    return {**result, "checklist": ui_settings.checklist()}


def _settings_llm_clear(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core import ui_settings

    result = ui_settings.clear_llm(payload)
    return {**result, "checklist": ui_settings.checklist()}


def _onboarding() -> dict[str, Any]:
    from butler.core import ui_settings

    items = ui_settings.checklist()
    done = sum(1 for item in items if item["done"])
    return _ok(items=items, done=done, total=len(items), complete=done == len(items))


# ── 待确认 ──────────────────────────────────────────────────────────


def _approvals(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core import ui_confirm

    return _ok(open=ui_confirm.list_open(), recent=ui_confirm.recent(20))


def _approvals_respond(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core import ui_confirm

    action_id = str(payload.get("id") or "").strip()
    if not action_id:
        return _fail("bad_request", "缺少 id")
    approved = bool(payload.get("approved"))
    result = ui_confirm.decide(action_id, approved, str(payload.get("note") or ""))
    if not result.get("success"):
        return result
    return _ok(action=result.get("action"))


# ── 计划模式 ────────────────────────────────────────────────────────


def _plan_call(payload: dict[str, Any], fn: Any) -> dict[str, Any]:
    """计划模式动作的统一外壳：校验 job_id、透传错误码、带回最新面板。"""
    job_id = str(payload.get("job_id") or "").strip()
    if not job_id:
        return _fail("bad_request", "缺少 job_id")
    result = fn(job_id, payload)
    if not result.get("success"):
        return result
    return _ok(plan=result.get("panel"), state=result.get("state"), prompt=result.get("prompt"))


def _plan_choose(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core import plan_gate

    return _plan_call(
        payload,
        lambda job_id, p: plan_gate.choose(
            job_id,
            str(p.get("item_id") or ""),
            [str(option) for option in p.get("options") or []],
            p.get("custom"),
        ),
    )


def _plan_focus(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core import plan_gate

    return _plan_call(payload, lambda job_id, p: plan_gate.focus(job_id, str(p.get("item_id") or "")))


def _plan_skip(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core import plan_gate

    return _plan_call(payload, lambda job_id, p: plan_gate.skip(job_id, str(p.get("item_id") or "")))


def _plan_rollback(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core import plan_gate

    return _plan_call(
        payload, lambda job_id, p: plan_gate.rollback(job_id, str(p.get("item_id") or ""))
    )


def _plan_start(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core import plan_gate

    return _plan_call(payload, lambda job_id, _p: plan_gate.start(job_id))


def _plan_back(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core import plan_gate

    return _plan_call(payload, lambda job_id, _p: plan_gate.back(job_id))


# ── 首屏 ────────────────────────────────────────────────────────────


def _bootstrap() -> dict[str, Any]:
    from butler.core import ui_confirm
    from butler.core.constants import BUTLER_MEMORY_DIR, DATA_DIR

    permission = {
        "mode": str(_config_get("agent.permission_mode", "default") or "default"),
        "auto_confirm": bool(_config_get("agent.auto_confirm", True)),
        "confirm_enabled": bool(_config_get("ui.confirm_enabled", True)),
        "confirm_timeout_seconds": float(_config_get("ui.confirm_timeout_seconds", 120) or 120),
    }
    from butler.core import ui_settings

    items = ui_settings.checklist()
    return _ok(
        version=_version(),
        llm=_llm_status(),
        onboarding={
            "items": items,
            "done": sum(1 for item in items if item["done"]),
            "total": len(items),
            "complete": all(item["done"] for item in items),
        },
        permission=permission,
        examples=_EXAMPLES,
        paths={
            "memory": str(BUTLER_MEMORY_DIR),
            "data": str(DATA_DIR),
        },
        waiting=len(ui_confirm.list_open()),
        server_time=time.time(),
        screens=[
            {"id": "today", "title": "今日"},
            {"id": "chat", "title": "对话"},
            {"id": "activity", "title": "活动"},
            {"id": "memory", "title": "记忆"},
            {"id": "billing", "title": "账单"},
            {"id": "software", "title": "软件"},
        ],
    )


def _software_list(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core.system.geek_uninstaller import main as geek

    query = str(payload.get("query") or "").strip().lower()
    data = geek.handle_request("list_software")
    items = data.get("items") or []
    if query:
        items = [item for item in items if query in str(item.get("name", "")).lower()]
    items.sort(key=lambda item: -(item.get("size") or 0))
    return _ok(count=len(items), items=items[:300])


def _software_plan(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core.system.geek_uninstaller import main as geek

    name = str(payload.get("name") or "").strip()
    if not name:
        return _fail("bad_request", "缺少 name")
    data = geek.handle_request("plan", name=name)
    if data.get("status") == "not_found":
        return _fail("not_found", str(data.get("message") or "没有这个软件"))
    if data.get("status") != "ok":
        return _fail("error", str(data.get("message") or "生成计划失败"))
    return _ok(plan=data)


def _software_apply(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core.system.geek_uninstaller import main as geek

    name = str(payload.get("name") or "").strip()
    if not name:
        return _fail("bad_request", "缺少 name")
    files = payload.get("files") or []
    registry_items = payload.get("registry") or []
    dry_run = bool(payload.get("dry_run", True))
    data = geek.handle_request(
        "apply",
        name=name,
        files=list(files) if isinstance(files, list) else [str(files)],
        registry=list(registry_items)
        if isinstance(registry_items, list)
        else [str(registry_items)],
        run_uninstaller=bool(payload.get("run_uninstaller", False)),
        dry_run=dry_run,
    )
    if data.get("status") == "not_found":
        return _fail("not_found", str(data.get("message") or "没有这个软件"))
    if data.get("status") != "ok":
        return _fail("error", str(data.get("message") or "执行失败"))
    return _ok(result=data)


def _software_quarantine(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core.system.geek_uninstaller import main as geek

    data = geek.handle_request("quarantine_list", limit=int(payload.get("limit", 20) or 20))
    return _ok(items=data.get("items") or [], count=data.get("count", 0))


def _software_restore(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core.system.geek_uninstaller import main as geek

    qid = str(payload.get("id") or "").strip()
    if not qid:
        return _fail("bad_request", "缺少 id")
    data = geek.handle_request("quarantine_restore", id=qid)
    if data.get("status") != "ok":
        return _fail("error", str(data.get("message") or "还原失败"))
    return _ok(result=data)


def _software_purge(payload: dict[str, Any]) -> dict[str, Any]:
    from butler.core.system.geek_uninstaller import main as geek

    qid = str(payload.get("id") or "").strip()
    if not qid:
        return _fail("bad_request", "缺少 id")
    data = geek.handle_request("quarantine_purge", id=qid)
    if data.get("status") != "ok":
        return _fail("error", str(data.get("message") or "删除失败"))
    return _ok(result=data)


# ── 分发 ────────────────────────────────────────────────────────────


def handle_ui_feature(action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """``/api/features/ui/{action}`` 的分发实现。"""
    payload = payload or {}
    handlers = {
        "bootstrap": lambda _p: _bootstrap(),
        "onboarding": lambda _p: _onboarding(),
        "settings/llm": lambda _p: _settings_llm(),
        "settings/llm/save": _settings_llm_save,
        "settings/llm/clear": _settings_llm_clear,
        "today": lambda _p: _today(),
        "activity": _activity,
        "activity/diff": _activity_diff,
        "activity/rewind": _activity_rewind,
        "memory/list": _memory_list,
        "memory/delete": _memory_delete,
        "memory/export": lambda _p: _memory_export(),
        "billing": _billing,
        "chat/start": _chat_start,
        "chat/poll": _chat_poll,
        "chat/stop": _chat_stop,
        "chat/history": _chat_history,
        "approvals/list": _approvals,
        "approvals/respond": _approvals_respond,
        "plan/choose": _plan_choose,
        "plan/focus": _plan_focus,
        "plan/skip": _plan_skip,
        "plan/start": _plan_start,
        "plan/back": _plan_back,
        "plan/rollback": _plan_rollback,
        "software/list": _software_list,
        "software/plan": _software_plan,
        "software/apply": _software_apply,
        "software/quarantine": _software_quarantine,
        "software/restore": _software_restore,
        "software/purge": _software_purge,
    }
    handler = handlers.get(action)
    if handler is None:
        return _fail("unknown_action", f"未知动作：{action}")
    try:
        return handler(payload)
    except Exception as exc:  # noqa: BLE001 - 页面永远要拿到一句能读懂的话
        logger.error("UI 接口错误 [%s]: %s", action, exc, exc_info=True)
        return _fail("internal_error", f"{type(exc).__name__}: {exc}")
