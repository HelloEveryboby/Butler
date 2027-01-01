"""网页对话框背后的作业管理器。

一个对话框请求不能被 HTTP 请求的生命周期绑住——Agent 跑一轮可能几十秒到几分钟，
中途还要停下来等人确认。所以这里把每次对话做成一个有 id 的后台作业：

    start()  → 立刻返回 job_id，线程里跑 Agent
    poll()   → 读状态、步骤、结果、本次花费
    stop()   → 请求中断（AgentRuntime 会在下一个安全点停下）

步骤来自 ``AgentRuntime.events`` 事件流，不再另造一份日志；
因此页面上看到的每一步，和运行时真正做的事是同一份数据。
"""

from __future__ import annotations

import contextlib
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("UIChat")

_READ_ONLY_TOOLS = {"read", "glob", "grep", "ls", "list_dir", "web_search"}
_MAX_STEPS = 300
_jobs: dict[str, ChatJob] = {}
_order: list[str] = []
_lock = threading.RLock()
_MAX_KEPT = 30


@dataclass
class ChatJob:
    id: str
    text: str
    session_id: str
    role: str = "supervisor"
    status: str = "running"  # running | waiting_confirm | done | failed | stopped
    started_at: float = field(default_factory=time.time)
    ended_at: float | None = None
    steps: list[dict[str, Any]] = field(default_factory=list)
    result: str = ""
    stop_reason: str = ""
    error: str = ""
    usage: dict[str, Any] = field(default_factory=dict)
    pending_ids: list[str] = field(default_factory=list)
    _runtime: Any = None
    _stop_requested: bool = False

    def add_step(self, kind: str, title: str, detail: str = "", **extra: Any) -> None:
        step = {
            "kind": kind,
            "title": title[:200],
            "detail": (detail or "")[:1200],
            "at": time.time(),
            **extra,
        }
        self.steps.append(step)
        if len(self.steps) > _MAX_STEPS:
            del self.steps[: len(self.steps) - _MAX_STEPS]

    def view(self, *, include_steps: bool = True) -> dict[str, Any]:
        data: dict[str, Any] = {
            "job_id": self.id,
            "text": self.text,
            "session_id": self.session_id,
            "role": self.role,
            "status": self.status,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "result": self.result,
            "stop_reason": self.stop_reason,
            "error": self.error,
            "usage": self.usage,
            "pending_ids": list(self.pending_ids),
            "step_count": len(self.steps),
        }
        if include_steps:
            data["steps"] = list(self.steps)
        return data


def _trim() -> None:
    with _lock:
        while len(_order) > _MAX_KEPT:
            oldest = _order.pop(0)
            _jobs.pop(oldest, None)
            with contextlib.suppress(Exception):  # 计划会话跟着作业一起回收
                from butler.core import plan_gate

                plan_gate.forget(oldest)


def start(
    text: str,
    *,
    session_id: str | None = None,
    role: str = "supervisor",
    confirm_timeout_s: float = 120.0,
    background: bool = True,
) -> dict[str, Any]:
    """开始一个对话作业，返回它的初始状态。"""
    text = (text or "").strip()
    if not text:
        return {"success": False, "error": "对话内容为空", "code": "empty"}

    job = ChatJob(
        id=f"job_{uuid.uuid4().hex[:10]}",
        text=text,
        session_id=session_id or f"web-{uuid.uuid4().hex[:8]}",
        role=role or "supervisor",
    )
    with _lock:
        _jobs[job.id] = job
        _order.append(job.id)
    _trim()

    if background:
        thread = threading.Thread(
            target=_run,
            args=(job, confirm_timeout_s),
            name=f"ui-chat-{job.id}",
            daemon=True,
        )
        thread.start()
        return {"success": True, "job": job.view(include_steps=False)}

    _run(job, confirm_timeout_s)
    return {"success": True, "job": job.view()}


def _build_agent(job: ChatJob) -> tuple[Any, Any]:
    from butler.agent.agent import Agent
    from butler.core.agent_memory import AgentMemory

    memory = AgentMemory()
    agent = Agent(role=job.role, memory=memory)
    return agent, agent.get_runtime()


def _confirm_handler(job: ChatJob, timeout_s: float):
    """网页会话的确认回调：只读放行，其余排队等人点，超时算不同意。"""
    try:
        from butler.core.agent_runtime.butler_adapter import _DANGEROUS_COMMAND_PATTERNS
    except Exception:  # pragma: no cover - 适配层改名时退化成保守拒绝
        _DANGEROUS_COMMAND_PATTERNS = [r"rm\s+-rf\s+/"]

    import re

    from butler.core import ui_confirm

    def handler(tool_name: str, arguments: dict[str, Any]) -> bool:
        name = (tool_name or "").strip()
        args = arguments or {}
        if name.lower() in _READ_ONLY_TOOLS:
            return True

        command = str(args.get("command") or "")
        if name.lower() in ("bash", "shell", "powershell", "cmd") and command:
            for pattern in _DANGEROUS_COMMAND_PATTERNS:
                if re.search(pattern, command):
                    job.add_step("denied", f"拦下危险命令：{name}", command[:300])
                    return False

        job.status = "waiting_confirm"
        job.add_step(
            "waiting",
            f"等你确认：{name}",
            ui_confirm.summarize(name, args),
        )
        approved = ui_confirm.request(
            name,
            args,
            session_id=job.session_id,
            job_id=job.id,
            timeout_s=timeout_s,
        )
        job.status = "stopped" if job._stop_requested else "running"
        job.add_step(
            "approved" if approved else "denied",
            ("已允许：" if approved else "未允许：") + name,
            ui_confirm.summarize(name, args),
        )
        return approved

    return handler


def _run(job: ChatJob, confirm_timeout_s: float) -> None:
    """线程主体：构造 Agent → 订阅事件 → 跑一轮 → 收拾结果。"""
    try:
        agent, runtime = _build_agent(job)
        job._runtime = runtime

        try:
            from butler.core import ui_confirm  # noqa: F401  确认队列延迟到用的时候再连库
            from package.core_utils.config_loader import config_loader

            enabled = config_loader.get("ui.confirm_enabled")
            if enabled is None or bool(enabled):
                runtime.config.auto_confirm_handler = _confirm_handler(job, confirm_timeout_s)
        except Exception as exc:  # noqa: BLE001
            logger.warning("装配确认回调失败，沿用原有行为: %s", exc)

        runtime.task_label = job.text[:120]
        _subscribe(runtime, job)

        # 计划模式：模糊需求先摊成选项卡等人点；点完再把这轮真正要做什么注入进去。
        text = job.text
        try:
            from butler.core import plan_gate

            plan_gate.install_direction_tool(runtime, job.id, timeout_s=max(10.0, confirm_timeout_s))
            plan_gate.guard_ambiguity(runtime)
            gate = plan_gate.open_for_job(
                job, runtime.config.llm_call_handler, timeout_s=max(10.0, confirm_timeout_s)
            )
            if gate.get("started") and gate.get("prompt"):
                text = f"{job.text}\n\n{gate['prompt']}"
        except Exception as exc:  # noqa: BLE001 - 计划模式坏了不能挡住正事
            logger.warning("计划模式接入失败，按原话执行: %s", exc)

        raw = agent.run_task(text, session_id=job.session_id)
        job.status = _status_from(raw)
        job.result = str(raw.get("report") or raw.get("response") or "").strip()
        job.stop_reason = str(raw.get("stop_reason") or "")
        try:
            job.usage = runtime.usage.to_dict(
                runtime.current_price(), runtime.config.max_total_tokens
            )
        except Exception:  # noqa: BLE001
            job.usage = {}
        job.add_step("done", "这一轮结束", job.result[:400])
        with contextlib.suppress(Exception):
            from butler.core import log_codec

            log_codec.record("TS", "OK" if job.status == "done" else "ER", job.text[:40])
    except Exception as exc:  # noqa: BLE001 - 任何异常都要变成页面上的一句话
        job.status = "failed"
        job.error = f"{type(exc).__name__}: {exc}"
        job.add_step("error", "执行失败", job.error)
        logger.warning("对话作业失败 %s: %s", job.id, exc)
        with contextlib.suppress(Exception):
            from butler.core import log_codec

            log_codec.record("TS", "ER", job.text[:40])
    finally:
        job.ended_at = time.time()


def _status_from(raw: dict[str, Any]) -> str:
    status = str(raw.get("status") or "").strip()
    if status == "completed":
        return "done"
    if status == "incomplete":
        return "done"
    if status == "stopped":
        return "stopped"
    if status:
        return "stopped" if status in ("budget_exceeded", "stopped") else "failed"
    return "done"


def _subscribe(runtime: Any, job: ChatJob) -> None:
    try:
        from butler.core.agent_runtime.types import EventType
    except Exception:  # pragma: no cover
        return

    def on_event(event: Any) -> None:
        try:
            data = event.data or {}
            if event.type == EventType.TOOL_CALL:
                job.add_step(
                    "tool",
                    f"调用 {data.get('tool_name') or '工具'}",
                    _preview(data.get("arguments")),
                    tool=data.get("tool_name"),
                )
            elif event.type in (EventType.TOOL_RESULT, EventType.TOOL_ERROR):
                text = str(data.get("content") or data.get("error") or "")
                job.add_step(
                    "result" if event.type == EventType.TOOL_RESULT else "error",
                    f"{data.get('tool_name') or '工具'} 返回",
                    text,
                )
            elif event.type == EventType.PERMISSION_REQUEST:
                job.add_step(
                    "waiting",
                    f"请求权限：{data.get('tool_name') or ''}",
                    _preview(data.get("arguments")),
                )
            elif event.type == EventType.MESSAGE and data.get("role") == "assistant":
                content = str(data.get("content") or "").strip()
                if content:
                    job.add_step("say", "它说", content)
        except Exception:  # noqa: BLE001 - 记录步骤不能打断执行
            pass

    try:
        runtime.events.subscribe_all(on_event)
    except Exception as exc:  # noqa: BLE001
        logger.warning("订阅事件流失败: %s", exc)


def _preview(value: Any) -> str:
    try:
        import json

        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False)[:800]
        return str(value or "")[:800]
    except Exception:  # noqa: BLE001
        return ""


def poll(job_id: str, *, include_steps: bool = True) -> dict[str, Any]:
    with _lock:
        job = _jobs.get(job_id)
    if job is None:
        return {"success": False, "error": "作业不存在或已过期", "code": "not_found"}

    payload = job.view(include_steps=include_steps)
    payload["turns"] = _job_turns(job)
    payload["changed_files"] = sum(int(turn.get("files") or 0) for turn in payload["turns"])
    try:
        from butler.core import plan_gate

        payload["plan"] = plan_gate.panel_for(job_id)
        payload["plan_overview"] = plan_gate.overview_for(job_id)
        if payload["plan"] and job.status == "running":
            payload["status"] = "waiting_plan"
    except Exception:  # noqa: BLE001 - 计划面板读不到不影响对话本身
        payload["plan"] = None
        payload["plan_overview"] = None
    try:
        from butler.core import ui_confirm

        waiting = [item for item in ui_confirm.list_open() if item.get("job_id") == job_id]
        payload["pending"] = waiting
        if waiting and job.status == "running":
            payload["status"] = "waiting_confirm"
    except Exception:  # noqa: BLE001
        payload["pending"] = []
    return {"success": True, "job": payload}


def _job_turns(job: ChatJob) -> list[dict[str, Any]]:
    """这次作业改过的文件轮次（按会话过滤，避免串到别的作业）。

    检查点表里 turn 是「本会话第几轮」，不同会话会重复，所以必须带 session_id。
    """
    try:
        from butler.core.agent_runtime.checkpoints import get_checkpoint_store

        return get_checkpoint_store().turns(session_id=job.session_id, limit=20)
    except Exception as exc:  # noqa: BLE001 - 读不到就当没改动，不影响对话本身
        logger.warning("读取作业改动失败 %s: %s", job.id, exc)
        return []


def stop(job_id: str) -> dict[str, Any]:
    with _lock:
        job = _jobs.get(job_id)
    if job is None:
        return {"success": False, "error": "作业不存在或已过期", "code": "not_found"}
    job._stop_requested = True
    try:
        from butler.core import plan_gate

        plan_gate.cancel(job_id, "用户中止了这次任务")
    except Exception as exc:  # noqa: BLE001 - 取消失败不影响停止执行
        logger.warning("取消计划模式失败 %s: %s", job_id, exc)
    runtime = job._runtime
    if runtime is not None:
        try:
            runtime.request_cancel()
        except Exception as exc:  # noqa: BLE001
            logger.warning("中断作业失败 %s: %s", job_id, exc)
    if job.status == "running":
        job.status = "stopped"
    job.add_step("stop", "已请求中断", "当前工具跑完就会停下")
    return {"success": True, "job": job.view(include_steps=False)}


def recent(limit: int = 10) -> list[dict[str, Any]]:
    with _lock:
        ids = list(reversed(_order))[: max(1, limit)]
        jobs = [(_jobs[i]) for i in ids if i in _jobs]
    return [job.view(include_steps=False) for job in jobs]


def get(job: ChatJob | str) -> ChatJob | None:
    key = job if isinstance(job, str) else job.id
    with _lock:
        return _jobs.get(key)
