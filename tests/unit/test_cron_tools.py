"""定时任务工具组测试：注册、创建、查询、修改、暂停、立即执行、读记录。"""

from __future__ import annotations

import pytest

import butler.core.cron as cron_mod
from butler.core.agent_runtime.cron_tools import register_cron_tools
from butler.core.agent_runtime.tool_registry import ToolRegistry
from butler.core.cron.runner import ExecResult, SchedulerRunner
from butler.core.cron.store import ScheduleStore


@pytest.fixture
def env(tmp_path, monkeypatch):
    store = ScheduleStore(tmp_path / "scheduled_tasks.db")
    runner = SchedulerRunner(
        store, executor=lambda task, run: ExecResult(output="审查完成：2 个有证据的问题")
    )
    monkeypatch.setattr(cron_mod, "get_store", lambda: store)
    monkeypatch.setattr(cron_mod, "get_runner", lambda: runner)

    registry = ToolRegistry()
    register_cron_tools(registry)
    return registry, store, runner


def call(registry, tool_name, **arguments):
    return registry.execute(tool_name, arguments)


def text(result) -> str:
    """失败结果把原因放在 error 里，成功结果放 content。"""
    return result.content or result.error or ""


def test_registers_seven_schedule_tools(env):
    registry, _, _ = env
    names = set(registry.list_names())
    assert {
        "schedule_create",
        "schedule_list",
        "schedule_get",
        "schedule_update",
        "schedule_control",
        "schedule_run_now",
        "schedule_runs",
    } <= names


def test_create_workday_task(env):
    registry, store, _ = env
    result = call(
        registry,
        "schedule_create",
        name="daily-code-review",
        prompt="每个工作日审查这个项目，只报有证据的问题。",
        kind="weekdays",
        at="09:00",
        mode="new",
        notify_policy="important",
    )
    assert result.success is True
    assert "工作日 09:00" in text(result)
    assert "每次开启新会话" in text(result)
    tasks = store.list_tasks()
    assert len(tasks) == 1
    assert tasks[0].notify_policy == "important"


def test_create_rejects_missing_prompt(env):
    registry, store, _ = env
    result = call(registry, "schedule_create", name="x", kind="daily", at="09:00")
    assert result.success is False
    assert "prompt" in text(result)
    assert store.list_tasks() == []


def test_create_surfaces_schedule_error_code(env):
    registry, _, _ = env
    result = call(
        registry,
        "schedule_create",
        name="x",
        prompt="p",
        kind="cron",
        expr="0 9 * *",
    )
    assert result.success is False
    assert "cron_field_count" in text(result) or "五段" in text(result)


def test_list_get_update_pause_resume(env):
    registry, store, _ = env
    call(registry, "schedule_create", name="t1", prompt="p", kind="daily", at="09:00")

    listed = call(registry, "schedule_list")
    assert listed.success is True
    assert "t1" in listed.content

    gotten = call(registry, "schedule_get", name="t1")
    assert "任务指令" in gotten.content

    updated = call(registry, "schedule_update", name="t1", prompt="改成只看 main 分支")
    assert updated.success is True
    assert store.find_by_name("t1").prompt == "改成只看 main 分支"

    paused = call(registry, "schedule_control", name="t1", action="pause")
    assert paused.success is True
    assert store.find_by_name("t1").enabled is False

    resumed = call(registry, "schedule_control", name="t1", action="resume")
    assert "下次" in resumed.content
    assert store.find_by_name("t1").enabled is True


def test_run_now_and_read_runs(env):
    registry, store, _ = env
    call(registry, "schedule_create", name="t1", prompt="p", kind="daily", at="09:00")

    ran = call(registry, "schedule_run_now", name="t1")
    assert ran.success is True
    assert "审查完成" in ran.content

    runs = call(registry, "schedule_runs", name="t1")
    assert runs.success is True
    assert "done" in runs.content
    assert "1.0s" in runs.content or "0.0s" in runs.content


def test_runs_reports_no_history_honestly(env):
    registry, _, _ = env
    call(registry, "schedule_create", name="t1", prompt="p", kind="daily", at="09:00")
    runs = call(registry, "schedule_runs", name="t1")
    assert "没有运行记录" in runs.content
    assert "不代表成功" in runs.content


def test_delete_keeps_runs_queryable(env):
    registry, store, _ = env
    call(registry, "schedule_create", name="t1", prompt="p", kind="daily", at="09:00")
    call(registry, "schedule_run_now", name="t1")

    deleted = call(registry, "schedule_control", name="t1", action="delete")
    assert "已有运行记录" in deleted.content

    task = store.find_by_name("t1")
    assert task is None  # 默认列表不含已删除
    task_id = store.list_tasks(include_deleted=True)[0].id
    after = call(registry, "schedule_runs", task_id=task_id)
    assert "done" in after.content


def test_unknown_task_is_reported(env):
    registry, _, _ = env
    result = call(registry, "schedule_get", task_id="task_nope")
    assert result.success is False
    assert "没找到" in text(result)
