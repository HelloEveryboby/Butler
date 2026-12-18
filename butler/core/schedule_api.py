"""定时任务的 HTTP 面 — 给 Web 控制台、手机 H5 与外部脚本用。

挂在 ``/api/features/schedule/{action}`` 上，与 git/session/computer 等模块共用
同一个分发入口；返回值一律是 JSON 友好的 dict（时间是 epoch 秒 + 本地时间串），
不做 Python 对象透传，前端不需要懂 dataclass。

动作：

    meta       枚举值（计划类型、运行模式、通知偏好、通道）—— 给表单用
    list       任务列表
    get        单个任务 + 最近运行
    runs       运行记录（分页）
    create     新建
    update     改指令/时间/模式/通知
    control    pause / resume / delete
    run_now    立即执行一次（真跑）

领域错误返回 ``{"success": false, "error": ..., "code": ...}`` 并保持 HTTP 200，
让前端按 ``success`` 分支即可；只有未捕获异常才会变成 500。
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)


# 视图字段表 —— 唯一的"前端可见字段"声明。
# 导出脚本（scripts/export_web_contract.py）据此生成 TS 类型，
# tests/unit/test_schedule_api.py 断言实际返回的 key 与这里一致，防止悄悄漂移。
TASK_VIEW_FIELDS: dict[str, str] = {
    "id": "string",
    "name": "string",
    "description": "string",
    "prompt": "string",
    "plan": "string",
    "schedule": "Record<string, unknown>",
    "timezone": "string",
    "mode": "Mode",
    "session_id": "string | null",
    "model": "string | null",
    "workdir": "string | null",
    "worktree": "boolean",
    "notify_policy": "NotifyPolicy",
    "notify_channel": "NotifyChannel",
    "policy": "TaskPolicy",
    "policy_text": "string",
    "enabled": "boolean",
    "deleted": "boolean",
    "next_run": "number | null",
    "next_run_local": "string | null",
    "last_run": "number | null",
    "last_run_local": "string | null",
    "last_status": "string | null",
    "last_error": "string | null",
    "missed_count": "number",
    "deferrals": "number",
}

RUN_VIEW_FIELDS: dict[str, str] = {
    "run_id": "string",
    "task_id": "string",
    "task_name": "string",
    "status": "string",
    "trigger": "string",
    "started_at": "number",
    "finished_at": "number | null",
    "duration_ms": "number | null",
    "session_id": "string | null",
    "missed": "number",
    "evidence": "string[]",
    "output": "string",
    "output_truncated": "boolean",
    "output_length": "number",
    "error": "string | null",
    "started_local": "string | null",
    "finished_local": "string | null",
}

SCHEDULE_ACTIONS = (
    "meta",
    "list",
    "get",
    "runs",
    "create",
    "update",
    "control",
    "run_now",
)


def _fmt(ts: float | None, tz_name: str) -> str | None:
    if not ts:
        return None
    try:
        tz = ZoneInfo(tz_name)
    except Exception:  # pragma: no cover - 时区数据异常时退回 UTC 展示
        tz = ZoneInfo("UTC")
    return datetime.fromtimestamp(ts, tz=tz).strftime("%Y-%m-%d %H:%M")


def _task_view(task: Any) -> dict[str, Any]:
    plan = task.summary().get("plan", "")
    return {
        "id": task.id,
        "name": task.name,
        "description": task.description,
        "prompt": task.prompt,
        "plan": plan,
        "schedule": task.schedule,
        "timezone": task.timezone,
        "mode": task.mode,
        "session_id": task.session_id,
        "model": task.model,
        "workdir": task.workdir,
        "worktree": task.worktree,
        "notify_policy": task.notify_policy,
        "notify_channel": task.notify_channel,
        "policy": task.summary().get("policy", {}),
        "policy_text": task.summary().get("policy_text", ""),
        "enabled": task.enabled,
        "deleted": task.deleted,
        "next_run": task.next_run,
        "next_run_local": _fmt(task.next_run, task.timezone),
        "last_run": task.last_run,
        "last_run_local": _fmt(task.last_run, task.timezone),
        "last_status": task.last_status,
        "last_error": task.last_error,
        "missed_count": task.missed_count,
        "deferrals": task.deferrals,
    }


def _run_view(run: Any, tz_name: str, *, output_limit: int = 2000) -> dict[str, Any]:
    summary: dict[str, Any] = dict(run.summary(output_limit=output_limit))
    summary["started_local"] = _fmt(run.started_at, tz_name)
    summary["finished_local"] = _fmt(run.finished_at, tz_name)
    return summary


def _config_get(key: str, default: Any = None) -> Any:
    try:
        from package.core_utils.config_loader import config_loader

        value = config_loader.get(key)
        return default if value is None else value
    except Exception:
        return default


_executor_ready = False


def ensure_executor(force: bool = False) -> bool:
    """保证 runner 上装的是真跑执行器；进程内只尝试一次。

    单独用 uvicorn 起网关做 UI 调试时不会走 ButlerRuntime.init，所以这里补一手；
    反过来，"只发事件"仍可用 agent.schedule_executor=event 显式选择。
    """
    global _executor_ready
    if _executor_ready and not force:
        return True
    try:
        from butler.core.cron.agent_executor import install

        install()
        _executor_ready = True
    except Exception as exc:  # pragma: no cover - 依赖缺失时保持事件执行器
        logger.warning("定时任务执行器注入失败：%s", exc)
    return _executor_ready


def _executor_status() -> dict[str, Any]:
    """执行器现状：是"真跑"还是只发事件，以及 LLM 是否就绪。

    控制台据此提示"立即执行会失败"，而不是让人点完才看到红字。
    """
    mode = str(_config_get("agent.schedule_executor", "agent") or "agent").lower()
    provider = ""
    ready = False
    if mode != "event":
        try:
            from butler.core.llm_providers import resolve_llm_config

            cfg = resolve_llm_config(_config_get)
            ready = bool(getattr(cfg, "is_usable", False))
            provider = str(getattr(cfg, "provider", "") or "")
        except Exception:  # pragma: no cover - 没装依赖时按未就绪处理
            ready = False
    return {"mode": mode, "llm_ready": ready, "provider": provider}


def _meta() -> dict[str, Any]:
    from butler.core.cron import notify
    from butler.core.cron.schedule import KINDS

    return {
        "success": True,
        "executor": _executor_status(),
        "kinds": [
            {"value": "once", "label": "一次", "needs": ["at"]},
            {"value": "every_minutes", "label": "每 N 分钟", "needs": ["minutes"]},
            {"value": "every_hours", "label": "每 N 小时", "needs": ["hours"]},
            {"value": "daily", "label": "每天", "needs": ["at"]},
            {"value": "weekdays", "label": "工作日", "needs": ["at"]},
            {"value": "weekly", "label": "每周", "needs": ["weekdays", "at"]},
            {"value": "monthly", "label": "每月", "needs": ["day", "at"]},
            {"value": "cron", "label": "自定义 Cron", "needs": ["expr"]},
        ][: len(KINDS)],
        "modes": [
            {"value": "continue", "label": "继续已有会话", "needs": ["session_id"]},
            {"value": "new", "label": "每次开启新会话"},
            {"value": "standalone", "label": "独立任务（沿用现有设置）"},
        ],
        "notify_policies": [
            {"value": "important", "label": "重要更新"},
            {"value": "every", "label": "每次运行结束"},
            {"value": "failures", "label": "仅失败时"},
            {"value": "off", "label": "关闭"},
        ],
        "notify_channels": [
            {"value": "desktop", "label": "桌面系统通知"},
            {"value": "im", "label": "IM 渠道"},
        ],
        "statuses": ["running", "done", "failed", "timeout", "deferred"],
        "policies_ok": list(notify.POLICIES),
    }


def handle_schedule_feature(action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """``/api/features/schedule/{action}`` 的分发实现。"""
    ensure_executor()
    from butler.core.cron import ScheduleError, get_runner, get_store, normalize_policy
    from butler.core.cron.schedule import payload_from_args

    payload = payload or {}
    store = get_store()

    if action == "meta":
        return _meta()

    if action == "list":
        tasks = store.list_tasks(include_deleted=bool(payload.get("include_deleted")))
        return {
            "success": True,
            "tasks": [_task_view(t) for t in tasks],
            "count": len(tasks),
            "server_time": datetime.now().timestamp(),
        }

    if action in ("get", "runs"):
        task_id = str(payload.get("task_id") or "").strip()
        task = (
            store.get(task_id)
            if task_id
            else store.find_by_name(str(payload.get("name") or "").strip())
        )
        if task is None:
            return {"success": False, "error": "任务不存在", "code": "not_found"}
        limit = int(payload.get("limit") or (10 if action == "get" else 20))
        runs = store.recent_runs(task.id, limit=max(1, min(limit, 100)))
        return {
            "success": True,
            "task": _task_view(task),
            "runs": [_run_view(run, task.timezone) for run in runs],
        }

    if action == "create":
        try:
            plan = payload_from_args(payload)
            from butler.core.cron.schedule import Schedule

            Schedule.from_dict(plan)
            task = store.create(
                name=str(payload.get("name") or "").strip(),
                prompt=str(payload.get("prompt") or "").strip(),
                schedule=plan,
                description=payload.get("description") or "",
                mode=payload.get("mode") or "standalone",
                session_id=payload.get("session_id"),
                model=payload.get("model"),
                workdir=payload.get("workdir"),
                worktree=bool(payload.get("worktree")),
                notify_policy=normalize_policy(payload.get("notify_policy")),
                notify_channel=payload.get("notify_channel") or "desktop",
            )
        except ScheduleError as exc:
            return {"success": False, **exc.as_dict()}
        except Exception as exc:  # noqa: BLE001
            return {
                "success": False,
                "code": "create_failed",
                "error": f"{type(exc).__name__}: {exc}",
            }
        return {"success": True, "task": _task_view(task)}

    if action == "update":
        task_id = str(payload.get("task_id") or "").strip()
        task = store.get(task_id) if task_id else None
        if task is None:
            return {"success": False, "error": "任务不存在", "code": "not_found"}
        changed: list[str] = []
        for field in ("name", "description", "prompt"):
            if payload.get(field) is not None:
                setattr(task, field, str(payload[field]))
                changed.append(field)
        for field in ("mode", "session_id", "model", "workdir"):
            if payload.get(field) is not None:
                setattr(task, field, payload[field])
                changed.append(field)
        if payload.get("worktree") is not None:
            task.worktree = bool(payload["worktree"])
            changed.append("worktree")
        if payload.get("notify_policy"):
            task.notify_policy = normalize_policy(payload["notify_policy"])
            changed.append("notify_policy")
        if payload.get("notify_channel"):
            task.notify_channel = str(payload["notify_channel"])
            changed.append("notify_channel")
        if payload.get("kind"):
            try:
                plan = payload_from_args(payload)
                from butler.core.cron.schedule import Schedule

                schedule = Schedule.from_dict(plan)
            except ScheduleError as exc:
                return {"success": False, **exc.as_dict()}
            task.schedule = schedule.to_dict()
            task.timezone = schedule.timezone
            nxt = schedule.next_after(datetime.now(ZoneInfo(schedule.timezone)))
            task.next_run = nxt.timestamp() if nxt else None
            changed.append("schedule")
        if not changed:
            return {"success": False, "error": "没有要修改的字段", "code": "no_change"}
        store.save(task)
        return {"success": True, "task": _task_view(task), "changed": changed}

    if action == "control":
        task_id = str(payload.get("task_id") or "").strip()
        task = store.get(task_id) if task_id else None
        if task is None:
            return {"success": False, "error": "任务不存在", "code": "not_found"}
        verb = str(payload.get("action") or "").strip().lower()
        if verb == "pause":
            store.set_enabled(task.id, False)
        elif verb == "resume":
            store.set_enabled(task.id, True)
        elif verb == "delete":
            store.soft_delete(task.id)
        else:
            return {
                "success": False,
                "error": "action 只支持 pause / resume / delete",
                "code": "bad_action",
            }
        refreshed = store.get(task.id)
        return {"success": True, "task": _task_view(refreshed)}

    if action == "run_now":
        task_id = str(payload.get("task_id") or "").strip()
        task = store.get(task_id) if task_id else None
        if task is None:
            return {"success": False, "error": "任务不存在", "code": "not_found"}
        if task.deleted:
            return {"success": False, "error": "任务已删除", "code": "deleted"}
        try:
            run = get_runner().run_now(task.id)
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "code": "run_failed", "error": str(exc)}
        return {
            "success": True,
            "run": _run_view(run, task.timezone) if run else None,
            "task": _task_view(store.get(task.id)),
        }

    return {
        "success": False,
        "error": f"未知操作: {action}",
        "code": "unknown_action",
        "allowed": ["meta", "list", "get", "runs", "create", "update", "control", "run_now"],
    }
