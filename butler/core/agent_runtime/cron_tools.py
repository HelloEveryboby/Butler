"""定时任务工具组 — 让 Agent 真的能"把一段指令存下来，到点自己跑"。

七个工具，覆盖桌面端那套定时任务的完整操作面：

    schedule_create   新建任务（指令 + 时间规则 + 运行于哪个会话 + 通知偏好）
    schedule_list     列出任务（名称、计划、下次时间、状态）
    schedule_get      看一个任务的完整配置
    schedule_update   改指令/时间/通知偏好/运行模式
    schedule_control  暂停、恢复、删除
    schedule_run_now  立即执行一次（真干活，不是预览）
    schedule_runs     读运行记录（状态、耗时、输出摘要、关联会话）

结果一律来自 ``schedule_runs`` 表；没跑过就是没跑过，不根据任务指令推测。
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from .tool_registry import ToolRegistry
from .types import PermissionLevel

logger = logging.getLogger(__name__)


def _cron():
    from butler.core import cron

    return cron


def _fmt_ts(ts: float | None, tz_name: str) -> str:
    if not ts:
        return "—"
    try:
        tz = ZoneInfo(tz_name)
    except Exception:  # pragma: no cover
        tz = ZoneInfo("Asia/Shanghai")
    return datetime.fromtimestamp(ts, tz=tz).strftime("%Y-%m-%d %H:%M")


def _build_schedule(args: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "kind": str(args.get("kind") or "").strip(),
        "timezone": str(args.get("timezone") or "Asia/Shanghai"),
    }
    kind = payload["kind"]
    if kind == "once":
        payload["at"] = args.get("at")
    elif kind == "every_minutes":
        payload["minutes"] = args.get("minutes", args.get("interval"))
    elif kind == "every_hours":
        payload["hours"] = args.get("hours", args.get("interval"))
    elif kind == "cron":
        payload["expr"] = args.get("expr")
    else:
        payload["at"] = args.get("at")
        if kind == "weekly":
            payload["weekdays"] = args.get("weekdays")
        if kind == "monthly":
            payload["day"] = args.get("day")
    return payload


def _task_line(task: Any) -> str:
    summary = task.summary()
    state = "已暂停" if not task.enabled else "启用中"
    if task.deleted:
        state = "已删除"
    return (
        f"- {task.name}（{task.id}）｜{summary['plan']}｜{state}｜"
        f"下次 {_fmt_ts(task.next_run, task.timezone)}｜"
        f"上次 {task.last_status or '尚未运行'}"
    )


def _schedule_create(arguments: dict[str, Any], **ctx: Any) -> dict[str, Any]:
    cron = _cron()
    name = str(arguments.get("name") or "").strip()
    prompt = str(arguments.get("prompt") or "").strip()
    if not name:
        return {"success": False, "error": "需要 name（便于查找的任务名）"}
    if not prompt:
        return {
            "success": False,
            "error": "需要 prompt（任务指令：做什么、输出什么；每次新会话时尤其要写足上下文）",
        }
    try:
        store = cron.get_store()
        task = store.create(
            name=name,
            prompt=prompt,
            schedule=_build_schedule(arguments),
            description=arguments.get("description") or "",
            mode=arguments.get("mode") or "standalone",
            session_id=arguments.get("session_id"),
            model=arguments.get("model"),
            workdir=arguments.get("workdir"),
            notify_policy=cron.normalize_policy(arguments.get("notify_policy")),
            notify_channel=arguments.get("notify_channel") or "desktop",
        )
    except cron.ScheduleError as exc:
        return {"success": False, **exc.as_dict()}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"创建失败：{type(exc).__name__}: {exc}"}

    summary = task.summary()
    return {
        "success": True,
        "content": (
            f"已创建定时任务「{task.name}」（{task.id}）\n"
            f"计划：{summary['plan']}\n"
            f"运行于：{_mode_text(task.mode, task.session_id)}\n"
            f"通知：{task.notify_policy} / {task.notify_channel}\n"
            f"首次执行：{_fmt_ts(task.next_run, task.timezone)}\n"
            "注意事项：任务在本机执行，需要应用开着；错过只补跑一次，周期任务不会重放。"
        ),
        "task": summary,
    }


def _mode_text(mode: str, session_id: str | None) -> str:
    if mode == "continue":
        return f"继续会话 {session_id}"
    if mode == "new":
        return "每次开启新会话"
    return "独立任务（沿用现有设置）"


def _schedule_list(arguments: dict[str, Any], **ctx: Any) -> dict[str, Any]:
    cron = _cron()
    tasks = cron.get_store().list_tasks(
        include_deleted=bool(arguments.get("include_deleted")),
        enabled_only=bool(arguments.get("enabled_only")),
    )
    if not tasks:
        return {"success": True, "content": "当前没有定时任务。"}
    lines = [f"共 {len(tasks)} 个定时任务："]
    lines.extend(_task_line(task) for task in tasks)
    return {"success": True, "content": "\n".join(lines), "count": len(tasks)}


def _resolve(arguments: dict[str, Any]):
    cron = _cron()
    store = cron.get_store()
    task_id = str(arguments.get("task_id") or "").strip()
    if task_id:
        return store.get(task_id)
    name = str(arguments.get("name") or "").strip()
    if name:
        return store.find_by_name(name)
    return None


def _schedule_get(arguments: dict[str, Any], **ctx: Any) -> dict[str, Any]:
    task = _resolve(arguments)
    if task is None:
        return {"success": False, "error": "没找到这个任务，请用 task_id 或准确的任务名"}
    runs = _cron().get_store().recent_runs(task.id, limit=3)
    lines = [
        f"{task.name}（{task.id}）",
        f"计划：{task.summary()['plan']}",
        f"运行于：{_mode_text(task.mode, task.session_id)}",
        f"通知：{task.notify_policy} / {task.notify_channel}",
        f"状态：{'启用' if task.enabled else '暂停'}{'（已删除）' if task.deleted else ''}",
        f"下次：{_fmt_ts(task.next_run, task.timezone)}｜上次：{_fmt_ts(task.last_run, task.timezone)} {task.last_status or ''}",
        f"错过补跑：{task.missed_count} 次｜会话忙延后：{task.deferrals} 次",
        "任务指令：\n" + (task.prompt or "（空）"),
    ]
    if runs:
        lines.append("最近运行：")
        for run in runs:
            lines.append(
                f"- {_fmt_ts(run.started_at, task.timezone)}｜{run.status}｜"
                f"{(run.duration_ms or 0) / 1000:.1f}s"
            )
    return {"success": True, "content": "\n".join(lines), "task": task.summary()}


def _schedule_update(arguments: dict[str, Any], **ctx: Any) -> dict[str, Any]:
    cron = _cron()
    store = cron.get_store()
    task = _resolve(arguments)
    if task is None:
        return {"success": False, "error": "没找到这个任务"}
    changed: list[str] = []
    for field in ("name", "description", "prompt"):
        value = arguments.get(field)
        if value is not None:
            setattr(task, field, str(value))
            changed.append(field)
    if arguments.get("mode"):
        task.mode = str(arguments["mode"])
        changed.append("mode")
    if arguments.get("session_id") is not None:
        task.session_id = arguments.get("session_id") or None
        changed.append("session_id")
    if arguments.get("notify_policy"):
        task.notify_policy = cron.normalize_policy(arguments["notify_policy"])
        changed.append("notify_policy")
    if arguments.get("notify_channel"):
        task.notify_channel = str(arguments["notify_channel"])
        changed.append("notify_channel")
    if arguments.get("kind"):
        try:
            plan = cron.parse_schedule(_build_schedule(arguments))
        except cron.ScheduleError as exc:
            return {"success": False, **exc.as_dict()}
        task.schedule = plan.to_dict()
        task.timezone = plan.timezone
        nxt = plan.next_after(datetime.now(ZoneInfo(plan.timezone)))
        task.next_run = nxt.timestamp() if nxt else None
        changed.append("schedule")
    if not changed:
        return {"success": False, "error": "没有提供要修改的字段"}
    store.save(task)
    return {
        "success": True,
        "content": f"已更新「{task.name}」：{', '.join(changed)}。下次 {_fmt_ts(task.next_run, task.timezone)}",
        "task": task.summary(),
    }


def _schedule_control(arguments: dict[str, Any], **ctx: Any) -> dict[str, Any]:
    cron = _cron()
    store = cron.get_store()
    task = _resolve(arguments)
    if task is None:
        return {"success": False, "error": "没找到这个任务"}
    action = str(arguments.get("action") or "").strip().lower()
    if action == "pause":
        store.set_enabled(task.id, False)
        return {"success": True, "content": f"已暂停「{task.name}」，不会自动触发。"}
    if action == "resume":
        updated = store.set_enabled(task.id, True)
        nxt = _fmt_ts(updated.next_run, updated.timezone) if updated else "—"
        return {"success": True, "content": f"已恢复「{task.name}」，下次 {nxt}。"}
    if action == "delete":
        store.soft_delete(task.id)
        return {
            "success": True,
            "content": (
                f"已删除「{task.name}」的计划，后续不会执行；"
                "已有运行记录与聊天卡片保留，仍可用 schedule_runs 查询。"
            ),
        }
    return {"success": False, "error": "action 只支持 pause / resume / delete"}


def _schedule_run_now(arguments: dict[str, Any], **ctx: Any) -> dict[str, Any]:
    cron = _cron()
    task = _resolve(arguments)
    if task is None:
        return {"success": False, "error": "没找到这个任务"}
    try:
        run = cron.get_runner().run_now(task.id)
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"执行失败：{type(exc).__name__}: {exc}"}
    if run is None:  # pragma: no cover
        return {"success": False, "error": "调度器没有返回运行记录"}
    return {
        "success": True,
        "content": (
            f"「{task.name}」已执行一次（{run.id}）：{run.status}，"
            f"耗时 {(run.duration_ms or 0) / 1000:.1f}s。\n"
            f"输出摘要：{(run.output or '（无输出）')[:600]}\n"
            "提示：立即执行会真实产生副作用，与自动触发等价。"
        ),
        "run": run.summary(),
    }


def _schedule_runs(arguments: dict[str, Any], **ctx: Any) -> dict[str, Any]:
    cron = _cron()
    store = cron.get_store()
    task = _resolve(arguments)
    if task is None:
        return {"success": False, "error": "没找到这个任务"}
    limit = int(arguments.get("limit") or 5)
    runs = store.recent_runs(task.id, limit=max(1, min(limit, 50)))
    if not runs:
        return {
            "success": True,
            "content": f"「{task.name}」还没有运行记录。没有记录不代表成功。",
        }
    lines = [f"「{task.name}」最近 {len(runs)} 次运行："]
    for run in runs:
        lines.append(
            f"- {_fmt_ts(run.started_at, task.timezone)}｜{run.status}｜"
            f"{(run.duration_ms or 0) / 1000:.1f}s｜触发 {run.trigger}"
            + (f"｜补跑前错过 {run.missed} 次" if run.missed else "")
        )
        if run.error:
            lines.append(f"  错误：{run.error.splitlines()[0][:200]}")
        if run.output:
            preview = run.output.strip().replace("\n", " ")[:300]
            lines.append(f"  输出：{preview}")
        if run.session_id:
            lines.append(f"  会话：{run.session_id}")
    return {"success": True, "content": "\n".join(lines), "runs": [r.summary() for r in runs]}


_KIND_DOC = (
    "once（一次，需 at=ISO 时间）、every_minutes（需 minutes）、every_hours（需 hours）、"
    "daily（at=HH:MM）、weekdays（工作日，at=HH:MM）、weekly（需 weekdays=[0-6]，0=周一，at=HH:MM）、"
    "monthly（需 day=1-31，at=HH:MM）、cron（需 expr='分 时 日 月 星期'）"
)

_SCHEDULE_PROPS = {
    "kind": {"type": "string", "enum": ["once", "every_minutes", "every_hours", "daily", "weekdays", "weekly", "monthly", "cron"], "description": _KIND_DOC},
    "at": {"type": "string", "description": "HH:MM（日历型）或 2026-12-18 09:00（一次性）"},
    "weekdays": {"type": "array", "items": {"type": "integer"}, "description": "weekly 用，0=周一 … 6=周日"},
    "day": {"type": "integer", "description": "monthly 用，1-31"},
    "minutes": {"type": "integer", "description": "every_minutes 的 N"},
    "hours": {"type": "integer", "description": "every_hours 的 N"},
    "expr": {"type": "string", "description": "cron 的五段表达式，例如 0 9 * * 1-5"},
    "timezone": {"type": "string", "description": "默认 Asia/Shanghai；周期与一次性都按这个时区算"},
    "mode": {"type": "string", "enum": ["continue", "new", "standalone"], "description": "continue=继续已有会话（需 session_id）；new=每次新会话；standalone=独立任务"},
    "session_id": {"type": "string", "description": "mode=continue 时的目标会话"},
    "notify_policy": {"type": "string", "enum": ["important", "every", "failures", "off"], "description": "重要更新/每次/仅失败/关闭"},
    "notify_channel": {"type": "string", "enum": ["desktop", "im"], "description": "桌面系统通知或已配置的 IM 渠道"},
}


def register_cron_tools(registry: ToolRegistry) -> None:
    registry.register(
        handler=_schedule_create,
        name="schedule_create",
        description=(
            "Save a task instruction and run it later on a calendar rule. "
            "Supports once / every N minutes / every N hours / daily / weekdays / weekly / "
            "monthly / 5-field cron, with its own timezone.\n"
            "Write `prompt` as a self-contained instruction: what to do and what to output. "
            "`mode` decides where it runs: continue an existing session, open a new one each "
            "time, or run standalone. Missed runs are caught up once, never replayed."
        ),
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "便于查找的任务名，例如 daily-code-review"},
                "prompt": {"type": "string", "description": "任务指令：做什么、输出什么"},
                "description": {"type": "string", "description": "可选备注"},
                **_SCHEDULE_PROPS,
            },
            "required": ["name", "prompt", "kind"],
        },
        permission_level=PermissionLevel.ALWAYS_ALLOW,
        is_read_only=False,
        is_concurrency_safe=False,
    )

    registry.register(
        handler=_schedule_list,
        name="schedule_list",
        description="List scheduled tasks with plan, next run time and last status.",
        parameters={
            "type": "object",
            "properties": {
                "include_deleted": {"type": "boolean", "description": "包含已删除的计划"},
                "enabled_only": {"type": "boolean", "description": "只看启用中的"},
            },
        },
        permission_level=PermissionLevel.ALWAYS_ALLOW,
        is_read_only=True,
        is_concurrency_safe=True,
    )

    registry.register(
        handler=_schedule_get,
        name="schedule_get",
        description="Show one task's full configuration, including its instruction text and last runs.",
        parameters={
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "name": {"type": "string", "description": "任务名（task_id 未知时用）"},
            },
        },
        permission_level=PermissionLevel.ALWAYS_ALLOW,
        is_read_only=True,
        is_concurrency_safe=True,
    )

    registry.register(
        handler=_schedule_update,
        name="schedule_update",
        description=(
            "Edit an existing task: instruction, name, description, run mode, session, "
            "notification preference, or the schedule itself (pass kind + its parameters)."
        ),
        parameters={
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "name": {"type": "string"},
                "prompt": {"type": "string"},
                "description": {"type": "string"},
                **_SCHEDULE_PROPS,
            },
        },
        permission_level=PermissionLevel.ALWAYS_ALLOW,
        is_read_only=False,
        is_concurrency_safe=False,
    )

    registry.register(
        handler=_schedule_control,
        name="schedule_control",
        description=(
            "Pause, resume or delete a scheduled task. Delete stops future runs but keeps "
            "past run records and chat cards."
        ),
        parameters={
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "name": {"type": "string"},
                "action": {"type": "string", "enum": ["pause", "resume", "delete"]},
            },
            "required": ["action"],
        },
        permission_level=PermissionLevel.ALWAYS_ALLOW,
        is_read_only=False,
        is_concurrency_safe=False,
    )

    registry.register(
        handler=_schedule_run_now,
        name="schedule_run_now",
        description=(
            "Run a scheduled task immediately. This performs the real work and has the same "
            "side effects as an automatic trigger — it is not a preview."
        ),
        parameters={
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "name": {"type": "string"},
            },
        },
        permission_level=PermissionLevel.ALWAYS_ALLOW,
        is_read_only=False,
        is_concurrency_safe=False,
    )

    registry.register(
        handler=_schedule_runs,
        name="schedule_runs",
        description=(
            "Read saved run records for a task: status (running/done/failed/timeout), "
            "duration, output summary and session. Use this instead of guessing from the "
            "instruction. A running or missing record does not mean success."
        ),
        parameters={
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "name": {"type": "string"},
                "limit": {"type": "integer", "description": "默认 5，最多 50"},
            },
        },
        permission_level=PermissionLevel.ALWAYS_ALLOW,
        is_read_only=True,
        is_concurrency_safe=True,
    )

    logger.info(
        "Registered schedule tools: schedule_create/list/get/update/control/run_now/runs"
    )
