"""把定时任务真正接到 AgentRuntime 上。

默认执行器只发事件；这个执行器让「立即执行」和到期触发都真的跑一轮 Agent 循环：

    mode=continue   带 session_id 续跑该会话（resume=True），沿用它的历史
    mode=new        每次一个干净会话（不传 session_id）
    mode=standalone 同 new，但沿用全局配置的权限与工作目录

几条刻意的约束：

1. **不悄悄提权**：定时任务默认沿用 ``agent.auto_confirm``；想单独收紧就配
   ``agent.schedule_auto_confirm: false``（此时非只读工具会被拒绝）。
   高危命令（``rm -rf /``、``mkfs``、``shutdown``…）无论怎么配都拒绝。
2. **超时会真的收口**：Agent 循环在子线程里跑，到点先 ``request_cancel()`` 再记
   ``timeout``。Python 杀不掉线程，所以这里只保证"记录与取消"，不假装进程已死。
3. **状态如实映射**：``completed`` → done；``incomplete``（撞 max_turns / 长度上限）
   与 ``failed`` → failed，并把原因写进 ``error``，不把未收敛当成功。
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable
from typing import Any

from butler.core.cron import policy as policy_mod
from butler.core.cron.policy import RunContext, TaskPolicy
from butler.core.cron.runner import ExecResult
from butler.core.cron.store import (
    MODE_CONTINUE,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_NEEDS_CONFIRM,
    STATUS_TIMEOUT,
    RunRecord,
    ScheduledTask,
)

logger = logging.getLogger(__name__)

_URL_RE = re.compile(r"https?://[^\s<>\"'）)\]】，。；]+", re.IGNORECASE)
_MAX_EVIDENCE = 12


def _config_get(key: str, default: Any = None) -> Any:
    try:
        from package.core_utils.config_loader import config_loader

        value = config_loader.get(key)
        return default if value is None else value
    except Exception:
        return default


def _permit(parent_allows: bool) -> bool:
    """在父类的权限判断之上再叠一层定时任务专用开关。"""
    if not parent_allows:
        return False
    return bool(_config_get("agent.schedule_auto_confirm", True))


def build_default_agent(**kwargs: Any) -> Any:
    """构造默认 Agent（延迟导入，避免把 LLM 依赖带进 cron 包）。"""
    from butler.agent.agent import Agent

    class ScheduledAgent(Agent):
        """定时任务专用：在 ``agent.auto_confirm`` 之上再叠一层专用开关。"""

        def _auto_confirm(self, tool_name: str, arguments: dict[str, Any]) -> bool:
            return _permit(super()._auto_confirm(tool_name, arguments))

    return ScheduledAgent(role="supervisor", **kwargs)


class AgentTaskExecutor:
    """``SchedulerRunner`` 的执行器：一次调用 = 一轮真实 Agent。"""

    def __init__(
        self,
        agent_factory: Callable[..., Any] | None = None,
        *,
        timeout_seconds: int = 1800,
        max_turns: int | None = None,
    ) -> None:
        self.agent_factory = agent_factory or build_default_agent
        self.timeout_seconds = timeout_seconds
        self.max_turns = max_turns

    def __call__(self, task: ScheduledTask, run: RunRecord) -> ExecResult:
        policy = TaskPolicy.from_dict(task.policy)
        context = RunContext(task_id=task.id, policy=policy)

        kwargs: dict[str, Any] = {
            "system_prompt_suffix": _execution_brief(task, policy),
            "policy_context": context,
        }
        if task.workdir:
            kwargs["workspace_root"] = task.workdir
        if self.max_turns:
            kwargs["max_turns"] = self.max_turns

        try:
            agent = self.agent_factory(**kwargs)
        except Exception as exc:  # noqa: BLE001 - 构造失败要落成失败记录
            logger.warning("定时任务 %s 无法创建 Agent：%s", task.id, exc)
            return ExecResult(status=STATUS_FAILED, error=f"无法创建 Agent：{exc}")

        resume = task.mode == MODE_CONTINUE and bool(task.session_id)
        holder: dict[str, Any] = {}

        def work() -> None:
            # 策略绑在这条线程上：browser 等工具在别的线程里被调用时看不到它，
            # 所以整个 run_task 都在这条绑定了上下文的线程里跑。
            try:
                with policy_mod.bind(context):
                    if resume:
                        holder["result"] = agent.run_task(
                            task.prompt, session_id=task.session_id, resume=True
                        )
                    else:
                        holder["result"] = agent.run_task(task.prompt)
            except BaseException as exc:  # noqa: BLE001 - 线程里必须兜住一切
                holder["error"] = exc

        thread = threading.Thread(target=work, name=f"cron-run-{task.id}", daemon=True)
        thread.start()
        thread.join(self.timeout_seconds)

        if thread.is_alive():
            self._request_cancel(agent)
            return ExecResult(
                status=STATUS_TIMEOUT,
                timeout=True,
                output=(
                    f"执行超过 {self.timeout_seconds} 秒仍未结束，已请求中断；"
                    "线程会自行收尾，本次记录判为超时。"
                ),
                error="timeout",
                session_id=task.session_id,
            )

        if "error" in holder:
            failure = holder["error"]
            return ExecResult(
                status=STATUS_FAILED,
                error=f"{type(failure).__name__}: {failure}",
                session_id=task.session_id,
            )

        raw = holder.get("result") or {}
        status_text = str(raw.get("status") or "")
        stop_reason = str(raw.get("stop_reason") or "")
        report = str(raw.get("report") or raw.get("response") or "").strip()
        turns = int(raw.get("turns") or 0)
        session_id = self._session_id(agent) or task.session_id
        evidence = _extract_evidence(report)
        usage = dict(raw.get("usage") or {})
        if int(usage.get("total_tokens") or 0) > 0:
            logger.info(
                "任务 %s 本次用量：%s tokens（输入 %s / 输出 %s，%s 次调用%s）",
                task.id,
                usage.get("total_tokens"),
                usage.get("prompt_tokens", 0),
                usage.get("completion_tokens", 0),
                usage.get("calls", 0),
                "，含估算" if usage.get("estimated") else "",
            )

        if status_text == "completed":
            if not context.blocked:
                _maybe_record_recipe(task, run, context)
            if context.blocked:
                # 事没做完不是能力问题，是策略在等人点头：如实落成"需确认"。
                blocked = "\n".join(f"- {item}" for item in context.blocked)
                return ExecResult(
                    status=STATUS_NEEDS_CONFIRM,
                    output=f"{report}\n\n【需确认】\n{blocked}".strip(),
                    error=context.blocked[0][:500],
                    session_id=session_id,
                    evidence=evidence,
                    changed=True,
                )
            return ExecResult(
                status=STATUS_DONE,
                output=report,
                session_id=session_id,
                evidence=evidence,
            )

        reason = {
            "incomplete": f"未收敛（{stop_reason}，{turns} 轮）",
            "failed": f"执行失败（{stop_reason}）",
        }.get(status_text, f"未预期的状态：{status_text or stop_reason}")
        return ExecResult(
            status=STATUS_FAILED,
            output=report,
            error=reason,
            session_id=session_id,
            evidence=evidence,
        )

    @staticmethod
    def _session_id(agent: Any) -> str | None:
        runtime = getattr(agent, "_runtime", None)
        return getattr(runtime, "session_id", None) if runtime is not None else None

    @staticmethod
    def _request_cancel(agent: Any) -> None:
        runtime = getattr(agent, "_runtime", None)
        cancel = getattr(runtime, "request_cancel", None)
        if callable(cancel):
            try:
                cancel()
            except Exception as exc:  # noqa: BLE001
                logger.warning("请求中断失败：%s", exc)


def install(*, timeout_seconds: int = 1800) -> bool:
    """把 Agent 执行器装进全局 runner。

    由 ``ButlerRuntime`` 调用；配置 ``agent.schedule_executor: event`` 可退回
    只发事件的默认实现（例如没有配 LLM key 的机器上不想让任务把错误刷进日志）。
    """
    from butler.core.cron import get_runner

    mode = str(_config_get("agent.schedule_executor", "agent") or "agent").lower()
    if mode == "event":
        logger.info("[Schedule] 使用事件总线执行器（agent.schedule_executor=event）")
        return False
    executor: Any = AgentTaskExecutor(timeout_seconds=timeout_seconds)
    if _recipe_enabled():
        from butler.core.cron.recipe import RecipeExecutor

        executor = RecipeExecutor(executor)
        logger.info("[Schedule] 固定步骤（recipe）已启用：命中则不调用模型")
    else:
        logger.info("[Schedule] 固定步骤（recipe）已关闭（agent.schedule_recipe=off）")
    get_runner().executor = executor
    logger.info("[Schedule] 已接入 Agent 执行器（超时 %ss）", timeout_seconds)
    return True


def _recipe_enabled() -> bool:
    return str(_config_get("agent.schedule_recipe", "auto") or "auto").lower() != "off"


def _maybe_record_recipe(task: ScheduledTask, run: RunRecord, context: RunContext) -> None:
    """一次跑通后把浏览器步骤固化成 recipe；抽不出校验词就不存。"""
    if not _recipe_enabled() or not context.trace:
        return
    from butler.core.cron.recipe import derive_recipe
    from butler.core.cron.store import get_store

    try:
        steps, expect = derive_recipe(context.trace)
        if not steps or not expect:
            return
        recipe = get_store().recipe_save(task.id, steps, expect, source_run=run.id)
        logger.info("任务 %s 已固化固定步骤：%s", task.id, recipe.describe())
    except Exception as exc:  # noqa: BLE001 - 记录 recipe 失败不影响本次结果
        logger.warning("固化固定步骤失败：%s", exc)


def _extract_evidence(report: str) -> list[str]:
    """从最终回答里取可核对的证据（URL），去重限量。"""
    seen: list[str] = []
    for match in _URL_RE.findall(report or ""):
        cleaned = match.rstrip(".,;")
        if cleaned not in seen:
            seen.append(cleaned)
        if len(seen) >= _MAX_EVIDENCE:
            break
    return seen


def _execution_brief(task: ScheduledTask, policy: TaskPolicy) -> str:
    """写进系统提示的执行契约：真的做、留证据、不许假装做完。"""
    return f"""

## 定时任务模式（无人值守）

你不是在聊天，你是在替用户执行一个已排定的任务：现在就把事做完，不要只写提醒。

- 任务：{task.name}（{task.id}）
- 执行策略：{policy.describe()}
- 上网页做事用 `browser` 工具（登录态持久化在用户 profile 里）：
  `open` → `snapshot` 看可点元素 → 按 ref `click` → 再 `snapshot` 核实。
- 跨次记住事实用 `schedule_state`（本任务 id 已自动带上）：例如「本周已领」「上次的收货地址」。
  开始前先 `schedule_state(action=get)` 查一下，别重复做已经做过的事。
- 策略拦下的动作（要花钱/下单）不要绕：把这一步写进结论，标注“需确认”，然后停下。
- 结束前必须核实结果（页面上真的出现“已加入库 / 已领取 / 订单号”这类字样），并在最终回答里给出：
  结论 / 证据（URL 或截图路径）/ 仍待办。
- 不要在没做成时说做成了。
"""
