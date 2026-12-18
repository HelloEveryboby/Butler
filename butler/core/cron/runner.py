"""执行器 — 什么时候真的开跑、跑成什么样、下次什么时候。

对齐桌面端行为的三条硬规则：

1. **错过只补一次**：任务到期时若进程/电脑没运行，恢复后补执行一次；周期任务
   不会把离线期间的每个周期都重放一遍。
2. **会话忙就延后**：绑定"继续已有会话"的任务，在目标会话正忙时推迟，而不是
   插进去和用户抢同一个会话。
3. **结果来自记录**：每次执行都留一条 run（运行中/已完成/失败/超时 + 耗时 +
   输出摘要），被问到结果时读记录，不根据任务指令猜。

真正的 Agent 调用通过 ``executor`` 注入：``SchedulerRunner(executor=...)``。
默认的 ``EventBusExecutor`` 只发事件（兼容旧版 ``cron:<id>`` 语义），
由宿主把事件接到自己的会话上。
"""

from __future__ import annotations

import logging
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from butler.core.cron import notify as notify_mod
from butler.core.cron.schedule import ONCE, Schedule
from butler.core.cron.store import (
    MODE_CONTINUE,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_TIMEOUT,
    RunRecord,
    ScheduledTask,
    ScheduleStore,
    get_store,
)

logger = logging.getLogger(__name__)


@dataclass
class ExecResult:
    status: str = STATUS_DONE
    output: str = ""
    error: str | None = None
    session_id: str | None = None
    changed: bool | None = None
    timeout: bool = False
    evidence: list[str] | None = None


class EventBusExecutor:
    """默认执行器：把任务交给事件总线，由宿主决定怎么开跑。"""

    def __call__(self, task: ScheduledTask, run: RunRecord) -> ExecResult:
        from butler.core.event_bus import event_bus

        event_bus.emit(f"cron:{task.id}", task=task, run=run)
        event_bus.emit(
            "schedule_run",
            task_id=task.id,
            run_id=run.id,
            mode=task.mode,
            prompt=task.prompt,
            session_id=task.session_id,
        )
        return ExecResult(
            status=STATUS_DONE,
            output="已交给事件总线执行（宿主未注入 Agent executor 时仅做调度）",
            session_id=task.session_id,
        )


class SchedulerRunner:
    def __init__(
        self,
        store: ScheduleStore | None = None,
        executor: Callable[[ScheduledTask, RunRecord], Any] | None = None,
        *,
        clock: Callable[[], float] | None = None,
        is_session_busy: Callable[[str], bool] | None = None,
        on_notify: Callable[[dict[str, Any]], None] | None = None,
        defer_seconds: int = 60,
        timeout_seconds: int = 1800,
    ) -> None:
        self.store = store or get_store()
        self.executor = executor or EventBusExecutor()
        self._clock = clock or time.time
        self._is_session_busy = is_session_busy or (lambda _sid: False)
        self._on_notify = on_notify
        self.defer_seconds = defer_seconds
        self.timeout_seconds = timeout_seconds

    # -- 对外 ------------------------------------------------------------- #

    def tick(self, now: float | None = None) -> list[RunRecord]:
        """跑一轮到期任务（宿主定时调用；间隔由宿主决定，1 分钟足够）。"""
        current = self._now(now)
        self.store.sweep_stale(current, self.timeout_seconds)
        fired: list[RunRecord] = []
        for task in self.store.due(current):
            fired.append(self.fire(task, now=current, trigger="auto"))
        return fired

    def startup_catch_up(self, now: float | None = None) -> list[RunRecord]:
        """应用刚恢复运行时调用：把错过的任务各补跑一次（不重放周期）。"""
        current = self._now(now)
        self.store.sweep_stale(current, self.timeout_seconds)
        fired: list[RunRecord] = []
        for task in self.store.due(current):
            fired.append(self.fire(task, now=current, trigger="catch_up"))
        return fired

    def run_now(self, task_id: str, now: float | None = None) -> RunRecord | None:
        """立即执行 —— 是真跑一次，不是预览。"""
        task = self.store.get(task_id)
        if task is None or task.deleted:
            raise KeyError(f"任务不存在：{task_id}")
        return self.fire(task, now=self._now(now), trigger="manual")

    def fire(
        self,
        task: ScheduledTask,
        *,
        now: float | None = None,
        trigger: str = "auto",
    ) -> RunRecord:
        current = self._now(now)
        plan = Schedule.from_dict(task.schedule)

        if (
            task.mode == MODE_CONTINUE
            and task.session_id
            and self._is_session_busy(task.session_id)
        ):
            return self.store.record_deferred(
                task,
                reason=f"目标会话 {task.session_id} 正忙，延后执行",
                now=current,
                until=current + self.defer_seconds,
            )

        missed = 0
        if trigger == "catch_up" and task.next_run is not None:
            missed = self._count_missed(plan, task.next_run, current)

        run = self.store.start_run(task, trigger=trigger, started_at=current, missed=missed)
        result = self._execute(task, run)
        status = STATUS_TIMEOUT if result.timeout else (result.status or STATUS_DONE)

        run = self.store.finish_run(
            run,
            status=status,
            output=result.output,
            error=result.error,
            evidence=result.evidence,
            session_id=result.session_id or task.session_id,
            finished_at=self._now(None),
        )

        # 下次时间
        task.last_run = run.started_at
        task.last_status = status
        task.last_error = result.error
        task.missed_count += missed
        if plan.kind == ONCE:
            task.enabled = False
            task.next_run = None
        else:
            nxt = plan.next_after(_dt(run.finished_at or current))
            task.next_run = nxt.timestamp() if nxt else None
            if nxt is None:
                task.enabled = False
        self.store.save(task)

        self._notify(task, run, changed=result.changed)
        return run

    # -- 内部 ------------------------------------------------------------- #

    def _execute(self, task: ScheduledTask, run: RunRecord) -> ExecResult:
        try:
            raw = self.executor(task, run)
        except Exception as exc:  # noqa: BLE001 - 执行失败要落成记录，不能抛给调度循环
            logger.warning("定时任务 %s 执行异常：%s", task.id, exc)
            return ExecResult(
                status=STATUS_FAILED,
                error=f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}",
            )
        if isinstance(raw, ExecResult):
            return raw
        if isinstance(raw, dict):
            return ExecResult(
                status=str(raw.get("status") or STATUS_DONE),
                output=str(raw.get("output") or ""),
                error=raw.get("error"),
                session_id=raw.get("session_id"),
                changed=raw.get("changed"),
                timeout=bool(raw.get("timeout")),
                evidence=_as_evidence(raw.get("evidence")),
            )
        if raw is None:
            return ExecResult()
        return ExecResult(output=str(raw))

    def _notify(self, task: ScheduledTask, run: RunRecord, *, changed: bool | None) -> None:
        payload = notify_mod.build_notification(task, run, changed=changed)
        if payload is None:
            return
        if self._on_notify is not None:
            try:
                self._on_notify(payload)
            except Exception as exc:  # noqa: BLE001
                logger.warning("通知投递失败：%s", exc)
            return
        from butler.core.event_bus import event_bus

        event_bus.emit("schedule_notify", **payload)

    @staticmethod
    def _count_missed(plan: Schedule, last_scheduled: float, now: float) -> int:
        """估算离线期间错过几次：已排定的那次算"本次补跑"，其余计为错过。"""
        try:
            occurrences = plan.occurrences_between(_dt(last_scheduled - 1.0), _dt(now), cap=500)
        except Exception:  # pragma: no cover - 计划异常时不要卡住调度
            return 0
        return max(0, len(occurrences) - 1)

    def _now(self, now: float | None) -> float:
        return float(now) if now is not None else float(self._clock())


def _dt(value: float) -> datetime:
    return datetime.fromtimestamp(value, tz=timezone.utc)


def _as_evidence(value: Any) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if str(item).strip()]
    return None


_default_runner: SchedulerRunner | None = None


def get_runner() -> SchedulerRunner:
    global _default_runner
    if _default_runner is None:
        _default_runner = SchedulerRunner()
    return _default_runner


def set_executor(executor: Callable[[ScheduledTask, RunRecord], Any]) -> None:
    """宿主把真实 Agent 执行接进来：``set_executor(my_executor)``。"""
    get_runner().executor = executor
