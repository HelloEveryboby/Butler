"""计划模式接线 —— 把 ``plan_mode`` 接到对话作业和页面上。

``plan_mode`` 只负责交互态，这里负责「什么时候用它」：

    - 开工前：``open_for_job`` 判断需求够不够模糊，够就让模型拆成工作项，
      挂上面板等人点；等到点「开始执行」才放行，超时就降级成直接执行。
    - 执行中：``install_direction_tool`` 给 Agent 一个 ``ask_direction`` 工具，
      遇到多个方向时阻塞等用户选，选完把答案作为工具结果还给它。
    - 面板读写：``choose/start/back/skip/rollback/focus/cancel`` 供前端经
      ``ui_api`` 调，改的是同一个会话对象。

会话按 ``job_id`` 存，和 ``ui_chat`` 的作业一一对应；进程内共享，不落库——
计划是一次对话里的事，进程没了它就没了。
"""

from __future__ import annotations

import contextlib
import logging
import threading
from typing import Any

from butler.core.agent_runtime.planner import _parse_json
from butler.core.plan_mode import (
    PlanSession,
    PlanState,
    assess_trigger,
    looks_ambiguous,
    plan_mode,
)

logger = logging.getLogger("PlanGate")

_DEFAULT_TIMEOUT = 180.0

_sessions: dict[str, PlanSession] = {}
_lock = threading.RLock()

_DECOMPOSE_PROMPT = (
    "你是任务拆解器。把用户这句模糊需求拆成 2-4 个工作项，每个工作项给 2-4 个预置选项。\n"
    "规则：工作项之间不重叠；选项要具体到能直接开工；只在用户没想清楚的地方拆，"
    "显然的部分不要硬凑；detail 用一句话说明这一项在决定什么。\n"
    'mode 只能是 "single"（单选）或 "multi"（多选）。\n'
    '只返回 JSON：{"items":[{"title":"...","detail":"...","mode":"single",'
    '"options":[{"label":"...","detail":"..."}]}]}'
)


# ---------------------------------------------------------------------------
# 拆解
# ---------------------------------------------------------------------------


def decompose(goal: str, llm_call: Any) -> list[dict[str, Any]] | None:
    """让模型把需求拆成工作项；拆不出来就返回 ``None``（降级为直接执行）。"""
    if llm_call is None:
        return None
    try:
        resp = llm_call(
            messages=[
                {"role": "system", "content": _DECOMPOSE_PROMPT},
                {"role": "user", "content": goal},
            ],
            tools=[],
        )
        content = resp.get("content", "") if isinstance(resp, dict) else ""
        raw_items = _parse_json(content).get("items") or []
    except Exception as exc:  # noqa: BLE001 - 拆解失败不该挡住正事
        logger.warning("计划模式拆解失败: %s", exc)
        return None

    items: list[dict[str, Any]] = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()
        options = [
            {
                "label": str(option.get("label") or option.get("title") or "").strip(),
                "detail": str(option.get("detail") or "").strip(),
            }
            for option in raw.get("options") or []
            if isinstance(option, dict) and str(option.get("label") or option.get("title") or "").strip()
        ]
        if not title or not options:
            continue
        items.append(
            {
                "title": title,
                "detail": str(raw.get("detail") or "").strip(),
                "mode": "multi" if str(raw.get("mode") or "").lower() == "multi" else "single",
                "options": options[:4],
            }
        )
        if len(items) >= 4:
            break
    return items or None


# ---------------------------------------------------------------------------
# 会话登记
# ---------------------------------------------------------------------------


def _register(job_id: str, session: PlanSession) -> None:
    with _lock:
        _sessions[job_id] = session


def get(job_id: str) -> PlanSession | None:
    with _lock:
        return _sessions.get(job_id)


def attach(job_id: str, goal: str, items: list[Any]) -> PlanSession:
    """直接挂一个计划会话：给不走模型拆解的入口（TUI、测试、外部调用）用。"""
    session = plan_mode.engage(job_id, goal, items)
    _register(job_id, session)
    return session


def panel_for(job_id: str) -> dict[str, Any] | None:
    session = get(job_id)
    return session.panel() if session is not None else None


def overview_for(job_id: str) -> dict[str, Any] | None:
    """面板收起后给页面留一条窄信息：已定几项、还能不能回滚改方向。"""
    session = get(job_id)
    if session is None:
        return None
    return {
        "session_id": job_id,
        "state": session.state.value,
        "can_rollback": session.state in (PlanState.EXECUTING, PlanState.INTERRUPTED),
        "items": [{"id": item.id, "title": item.title, "status": item.status} for item in session.items],
    }


def forget(job_id: str) -> bool:
    with _lock:
        return _sessions.pop(job_id, None) is not None


def _session_for(job_id: str, goal: str) -> PlanSession:
    """取会话；执行途中求助时可能压根没开过计划模式，这里补一个空计划载体。"""
    session = get(job_id)
    if session is not None and session.state in (PlanState.EXECUTING, PlanState.INTERRUPTED):
        return session
    session = plan_mode.engage(job_id, goal, [])
    session.start()
    _register(job_id, session)
    return session


def _step(job: Any, kind: str, title: str, detail: str = "") -> None:
    add_step = getattr(job, "add_step", None)
    if callable(add_step):
        with contextlib.suppress(Exception):  # 记步骤失败不影响主流程
            add_step(kind, title, detail)


def _set_status(job: Any, status: str) -> None:
    with contextlib.suppress(Exception):
        job.status = status


def _record(result: str, target: str) -> None:
    """关键动作落一行编码日志（PL=规划）；写不进去也不影响流程。"""
    from butler.core import log_codec

    log_codec.record("PL", result, target)


# ---------------------------------------------------------------------------
# 开工前拦截
# ---------------------------------------------------------------------------


def open_for_job(job: Any, llm_call: Any, *, timeout_s: float = _DEFAULT_TIMEOUT) -> dict[str, Any]:
    """开工前判断要不要进计划模式；返回 ``{triggered, started, prompt, reason}``。

    ``job`` 只要有 ``id`` / ``text`` / ``add_step`` / ``status`` 就够（便于测试替身）。
    """
    job_id = str(getattr(job, "id", "") or "")
    text = str(getattr(job, "text", "") or "").strip()
    decision = assess_trigger(text)
    if not decision.should_plan:
        return {"triggered": False, "started": False, "prompt": None, "reason": decision.reason}

    items = decompose(text, llm_call)
    if not items:
        return {"triggered": True, "started": False, "prompt": None, "reason": "拆不出工作项，直接做"}

    session = plan_mode.engage(job_id, text, items)
    _register(job_id, session)
    _record("OK", f"拆出 {len(items)} 项")
    _step(job, "plan", f"先定方向：{len(items)} 个点要你拍板", decision.reason)
    _set_status(job, "waiting_plan")

    outcome = session.wait_started(timeout_s)
    _set_status(job, "running")

    if outcome != "started":
        reason = "等太久没选" if outcome == "timeout" else "已取消"
        if session.visible:
            session.cancel(f"{reason}，先按原话做")
        _record("TO" if outcome == "timeout" else "SK", reason)
        _step(job, "plan", "没等到你选，先按原话做", session.cancel_reason)
        return {
            "triggered": True,
            "started": False,
            "prompt": None,
            "reason": session.cancel_reason or reason,
        }

    prompt = session.to_prompt()
    _record("OK", "按选定方向开工")
    _step(job, "plan", "按你选的方向开工", prompt)
    return {"triggered": True, "started": True, "prompt": prompt, "reason": ""}


# ---------------------------------------------------------------------------
# 执行途中求人
# ---------------------------------------------------------------------------

_NUDGE = (
    "【计划模式提醒】你上一句里出现了多个可选方向。方向分叉时不要替用户挑，"
    "调用 ask_direction 让用户拍板，再继续。"
)


def _ambiguous_turn(resp: Any) -> bool:
    """模型这一轮是否在正文里同时抛出多个方向（且没有直接调工具）。"""
    if not isinstance(resp, dict) or resp.get("tool_calls"):
        return False
    return looks_ambiguous(str(resp.get("content") or ""))


def guard_ambiguity(runtime: Any) -> bool:
    """自动判定：模型一句里出现多个方向时，下一轮塞一句提醒让它去弹面板。

    不改模型、不改运行时循环——只包一层 ``llm_call_handler``，出问题随时可摘。
    """
    config = getattr(runtime, "config", None)
    handler = getattr(config, "llm_call_handler", None)
    if not callable(handler) or getattr(handler, "_plan_guarded", False):
        return False

    pending = {"nudge": False}

    def guarded(*args: Any, **kwargs: Any) -> Any:
        from_kwargs = not args
        messages = kwargs.get("messages") if from_kwargs else args[0]
        rest = () if from_kwargs else args[1:]
        if pending["nudge"] and isinstance(messages, list):
            messages = [*messages, {"role": "system", "content": _NUDGE}]
            pending["nudge"] = False
        resp = handler(**{**kwargs, "messages": messages}) if from_kwargs else handler(
            messages, *rest, **kwargs
        )
        pending["nudge"] = _ambiguous_turn(resp)
        return resp

    guarded._plan_guarded = True  # type: ignore[attr-defined]
    config.llm_call_handler = guarded
    return True



def install_direction_tool(runtime: Any, job_id: str, *, timeout_s: float = _DEFAULT_TIMEOUT) -> bool:
    """给运行时装 ``ask_direction``：模型拿不准时能停下来问，而不是自己猜。"""
    register = getattr(getattr(runtime, "tools", None), "register", None)
    if not callable(register):
        return False
    try:
        from butler.core.agent_runtime.types import PermissionLevel
    except Exception as exc:  # noqa: BLE001
        logger.warning("装 ask_direction 失败: %s", exc)
        return False

    def handler(arguments: dict[str, Any], **_ctx: Any) -> dict[str, Any]:
        question = str(arguments.get("question") or "").strip()
        if not question:
            return {"success": False, "error": "缺少 question"}
        session = _session_for(job_id, question)
        popped = session.interrupt(
            question,
            arguments.get("options") or [],
            str(arguments.get("mode") or "single"),
        )
        if not popped.get("success"):
            return {"success": False, "error": str(popped.get("error") or "弹不出决策面板")}
        answer = session.wait_pending(timeout_s)
        if not answer:
            _record("TO", f"问：{question[:24]}")
            return {"success": True, "content": "用户没有选（或超时）。按你自己的最佳判断继续。"}
        _record("OK", f"问：{question[:24]}")
        return {"success": True, "content": f"用户的选择：{answer}"}

    register(
        handler=handler,
        name="ask_direction",
        description=(
            "当你有多个都不错的方案、需要用户拍板时调用。会弹出选项面板并等待用户选择，"
            "返回用户选了什么。只在方向真的分叉时用，别拿它确认琐事。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "要用户定的问题，一句话"},
                "mode": {
                    "type": "string",
                    "enum": ["single", "multi"],
                    "description": "single=单选（默认），multi=多选",
                },
                "options": {
                    "type": "array",
                    "description": "2-4 个预置选项",
                    "items": {
                        "type": "object",
                        "properties": {
                            "label": {"type": "string", "description": "选项名称"},
                            "detail": {"type": "string", "description": "一句话说明"},
                        },
                        "required": ["label"],
                    },
                },
            },
            "required": ["question", "options"],
        },
        permission_level=PermissionLevel.ALWAYS_ALLOW,
        is_read_only=True,
    )
    return True


# ---------------------------------------------------------------------------
# 面板读写（前端经 ui_api 调用）
# ---------------------------------------------------------------------------


def _wrap(session: PlanSession, result: dict[str, Any]) -> dict[str, Any]:
    if result.get("success"):
        result.setdefault("panel", session.panel())
    return result


def _no_session() -> dict[str, Any]:
    return {"success": False, "code": "no_session", "error": "这次对话没有待定的计划"}


def choose(
    job_id: str,
    item_id: str,
    options: list[str] | None = None,
    custom: str | None = None,
) -> dict[str, Any]:
    session = get(job_id)
    if session is None:
        return _no_session()
    return _wrap(session, session.choose(item_id, options or [], custom))


def focus(job_id: str, item_id: str) -> dict[str, Any]:
    session = get(job_id)
    if session is None:
        return _no_session()
    return _wrap(session, session.focus(item_id))


def skip(job_id: str, item_id: str) -> dict[str, Any]:
    session = get(job_id)
    if session is None:
        return _no_session()
    return _wrap(session, session.skip(item_id))


def start(job_id: str) -> dict[str, Any]:
    session = get(job_id)
    if session is None:
        return _no_session()
    return _wrap(session, session.start())


def back(job_id: str) -> dict[str, Any]:
    session = get(job_id)
    if session is None:
        return _no_session()
    return _wrap(session, session.back())


def rollback(job_id: str, item_id: str) -> dict[str, Any]:
    session = get(job_id)
    if session is None:
        return _no_session()
    return _wrap(session, session.rollback_to(item_id))


def cancel(job_id: str, reason: str = "") -> dict[str, Any]:
    session = get(job_id)
    if session is None:
        return _no_session()
    return _wrap(session, session.cancel(reason))
