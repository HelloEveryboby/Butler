"""Agent 执行器测试：模式、状态映射、超时收口、权限叠加、安装开关。

不碰真实模型：注入假的 agent_factory，只验证调度层与 Agent 之间的契约。
"""

from __future__ import annotations

import time

import butler.core.cron as cron_mod
import butler.core.cron.agent_executor as executor_mod
from butler.core.cron.agent_executor import AgentTaskExecutor, _permit, install
from butler.core.cron.recipe import RecipeExecutor
from butler.core.cron.store import (
    MODE_CONTINUE,
    MODE_NEW,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_TIMEOUT,
    RunRecord,
    ScheduledTask,
)


def make_task(**overrides) -> ScheduledTask:
    payload = {
        "id": "task_test",
        "name": "t",
        "prompt": "审查昨天到今天的提交",
        "schedule": {"kind": "daily", "at": "09:00", "timezone": "Asia/Shanghai"},
        "mode": MODE_NEW,
        "session_id": None,
    }
    payload.update(overrides)
    return ScheduledTask(**payload)


def make_run() -> RunRecord:
    return RunRecord(id="run_test", task_id="task_test", status="running", started_at=time.time())


class FakeRuntime:
    def __init__(self) -> None:
        self.session_id = "sess-run-1"
        self.cancelled = False

    def request_cancel(self) -> None:
        self.cancelled = True


class FakeAgent:
    def __init__(self, result=None, *, sleep=0.0, error=None) -> None:
        self.calls: list[dict] = []
        self._result = result or {
            "status": "completed",
            "report": "2 个有证据的问题",
            "stop_reason": "end_turn",
            "turns": 3,
        }
        self._sleep = sleep
        self._error = error
        self._runtime = FakeRuntime()

    def run_task(self, prompt, session_id=None, resume=False):
        self.calls.append({"prompt": prompt, "session_id": session_id, "resume": resume})
        if self._sleep:
            time.sleep(self._sleep)
        if self._error:
            raise self._error
        return self._result


def test_new_mode_runs_without_session():
    agent = FakeAgent()
    executor = AgentTaskExecutor(agent_factory=lambda **kw: agent)
    result = executor(make_task(), make_run())

    assert result.status == STATUS_DONE
    assert result.output == "2 个有证据的问题"
    assert result.session_id == "sess-run-1"
    assert agent.calls == [{"prompt": "审查昨天到今天的提交", "session_id": None, "resume": False}]


def test_continue_mode_resumes_given_session():
    agent = FakeAgent()
    executor = AgentTaskExecutor(agent_factory=lambda **kw: agent)
    task = make_task(mode=MODE_CONTINUE, session_id="sess-existing")

    result = executor(task, make_run())
    assert result.status == STATUS_DONE
    assert agent.calls[0]["session_id"] == "sess-existing"
    assert agent.calls[0]["resume"] is True


def test_continue_without_session_falls_back_to_fresh_run():
    agent = FakeAgent()
    executor = AgentTaskExecutor(agent_factory=lambda **kw: agent)
    executor(make_task(mode=MODE_CONTINUE, session_id=None), make_run())
    assert agent.calls[0]["resume"] is False


def test_workdir_is_passed_to_agent():
    seen = {}

    def factory(**kwargs):
        seen.update(kwargs)
        return FakeAgent()

    executor = AgentTaskExecutor(agent_factory=factory)
    executor(make_task(workdir="/tmp/project"), make_run())
    assert seen["workspace_root"] == "/tmp/project"


def test_incomplete_is_failed_not_done():
    agent = FakeAgent(
        result={
            "status": "incomplete",
            "report": "做到一半",
            "stop_reason": "max_turns",
            "turns": 25,
        }
    )
    executor = AgentTaskExecutor(agent_factory=lambda **kw: agent)
    result = executor(make_task(), make_run())
    assert result.status == STATUS_FAILED
    assert "未收敛" in (result.error or "")
    assert "max_turns" in (result.error or "")


def test_exception_in_agent_becomes_failed():
    agent = FakeAgent(error=RuntimeError("没有可用的 LLM 提供商"))
    executor = AgentTaskExecutor(agent_factory=lambda **kw: agent)
    result = executor(make_task(), make_run())
    assert result.status == STATUS_FAILED
    assert "没有可用的 LLM" in (result.error or "")


def test_agent_construction_failure_is_reported():
    def factory(**kwargs):
        raise RuntimeError("缺少依赖")

    result = AgentTaskExecutor(agent_factory=factory)(make_task(), make_run())
    assert result.status == STATUS_FAILED
    assert "无法创建 Agent" in (result.error or "")


def test_timeout_requests_cancel_and_marks_timeout():
    agent = FakeAgent(sleep=0.6)
    executor = AgentTaskExecutor(agent_factory=lambda **kw: agent, timeout_seconds=0.05)
    started = time.time()
    result = executor(make_task(), make_run())

    assert result.status == STATUS_TIMEOUT
    assert result.timeout is True
    assert time.time() - started < 0.6  # 没有被 sleep 拖满
    assert agent._runtime.cancelled is True


def test_permission_layer_can_tighten(monkeypatch):
    monkeypatch.setattr(executor_mod, "_config_get", lambda key, default=None: False)
    assert _permit(True) is False  # 定时任务专用开关关掉
    assert _permit(False) is False

    monkeypatch.setattr(executor_mod, "_config_get", lambda key, default=None: True)
    assert _permit(True) is True


def test_install_respects_event_mode(monkeypatch):
    class Runner:
        def __init__(self):
            self.executor = "event-default"

    runner = Runner()
    monkeypatch.setattr(cron_mod, "get_runner", lambda: runner)
    monkeypatch.setattr(executor_mod, "_config_get", lambda key, default=None: "event")

    assert install() is False
    assert runner.executor == "event-default"


def test_install_wires_agent_executor(monkeypatch):
    class Runner:
        def __init__(self):
            self.executor = "event-default"

    runner = Runner()
    monkeypatch.setattr(cron_mod, "get_runner", lambda: runner)
    monkeypatch.setattr(executor_mod, "_config_get", lambda key, default=None: "agent")

    assert install(timeout_seconds=42) is True
    # 默认外面套一层固定步骤：命中就不叫模型，未命中再回落到 Agent
    assert isinstance(runner.executor, RecipeExecutor)
    assert isinstance(runner.executor.fallback, AgentTaskExecutor)
    assert runner.executor.fallback.timeout_seconds == 42


def test_install_can_skip_recipe_wrapper(monkeypatch):
    class Runner:
        def __init__(self):
            self.executor = "event-default"

    runner = Runner()
    monkeypatch.setattr(cron_mod, "get_runner", lambda: runner)
    monkeypatch.setattr(
        executor_mod,
        "_config_get",
        lambda key, default=None: "off" if key == "agent.schedule_recipe" else "agent",
    )

    assert install(timeout_seconds=7) is True
    assert isinstance(runner.executor, AgentTaskExecutor)
