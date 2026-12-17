"""HTTP 面测试：/api/features/schedule/* 的每个动作，以及与前端共用的字段契约。"""

from __future__ import annotations

import pytest

import butler.core.cron as cron_mod
from butler.core.cron.runner import ExecResult, SchedulerRunner
from butler.core.cron.store import ScheduleStore
from butler.core.schedule_api import (
    RUN_VIEW_FIELDS,
    SCHEDULE_ACTIONS,
    TASK_VIEW_FIELDS,
    handle_schedule_feature,
)


@pytest.fixture
def env(tmp_path, monkeypatch):
    store = ScheduleStore(tmp_path / "scheduled_tasks.db")
    runner = SchedulerRunner(
        store, executor=lambda task, run: ExecResult(output="审查完成：2 个有证据的问题")
    )
    monkeypatch.setattr(cron_mod, "get_store", lambda: store)
    monkeypatch.setattr(cron_mod, "get_runner", lambda: runner)
    return store, runner


def make_task(store, **overrides):
    payload = {
        "name": "daily-code-review",
        "prompt": "审查昨天的提交，只报有证据的问题。",
        "kind": "weekdays",
        "at": "09:00",
        "mode": "new",
        "notify_policy": "important",
    }
    payload.update(overrides)
    return handle_schedule_feature("create", payload)


def test_meta_lists_all_enumerations(env):
    data = handle_schedule_feature("meta")
    assert data["success"] is True
    assert [item["value"] for item in data["kinds"]] == [
        "once",
        "every_minutes",
        "every_hours",
        "daily",
        "weekdays",
        "weekly",
        "monthly",
        "cron",
    ]
    assert [item["value"] for item in data["notify_policies"]] == [
        "important",
        "every",
        "failures",
        "off",
    ]
    assert data["statuses"] == ["running", "done", "failed", "timeout", "deferred"]


def test_create_returns_task_matching_declared_fields(env):
    data = make_task(env[0])
    assert data["success"] is True
    assert set(data["task"]) == set(TASK_VIEW_FIELDS)
    assert data["task"]["plan"].startswith("工作日 09:00")
    assert data["task"]["next_run_local"]


def test_create_reports_schedule_error_code(env):
    data = handle_schedule_feature(
        "create", {"name": "x", "prompt": "p", "kind": "cron", "expr": "0 9 * *"}
    )
    assert data["success"] is False
    assert data["code"] == "cron_field_count"


def test_list_and_get(env):
    created = make_task(env[0])["task"]
    listed = handle_schedule_feature("list")
    assert listed["count"] == 1
    assert listed["tasks"][0]["id"] == created["id"]

    detail = handle_schedule_feature("get", {"task_id": created["id"]})
    assert detail["success"] is True
    assert detail["runs"] == []


def test_get_unknown_task_is_domain_error(env):
    data = handle_schedule_feature("get", {"task_id": "task_missing"})
    assert data["success"] is False
    assert data["code"] == "not_found"


def test_update_changes_prompt_and_schedule(env):
    created = make_task(env[0])["task"]
    data = handle_schedule_feature(
        "update",
        {"task_id": created["id"], "prompt": "只看 main 分支", "kind": "daily", "at": "08:30"},
    )
    assert data["success"] is True
    assert set(data["changed"]) == {"prompt", "schedule"}
    assert data["task"]["plan"].startswith("每天 08:30")
    assert "main 分支" in data["task"]["prompt"]


def test_update_without_changes_is_rejected(env):
    created = make_task(env[0])["task"]
    data = handle_schedule_feature("update", {"task_id": created["id"]})
    assert data["code"] == "no_change"


def test_pause_resume_delete(env):
    store, _ = env
    created = make_task(store)["task"]

    paused = handle_schedule_feature("control", {"task_id": created["id"], "action": "pause"})
    assert paused["task"]["enabled"] is False
    assert store.due(paused["task"]["next_run"] + 1) == []

    resumed = handle_schedule_feature("control", {"task_id": created["id"], "action": "resume"})
    assert resumed["task"]["enabled"] is True

    deleted = handle_schedule_feature("control", {"task_id": created["id"], "action": "delete"})
    assert deleted["task"]["deleted"] is True
    assert handle_schedule_feature("list")["count"] == 0
    assert handle_schedule_feature("list", {"include_deleted": True})["count"] == 1


def test_run_now_records_run_matching_declared_fields(env):
    created = make_task(env[0])["task"]
    data = handle_schedule_feature("run_now", {"task_id": created["id"]})
    assert data["success"] is True
    assert data["run"]["status"] == "done"
    assert set(data["run"]) == set(RUN_VIEW_FIELDS)
    assert "审查完成" in data["run"]["output"]

    runs = handle_schedule_feature("runs", {"task_id": created["id"]})
    assert len(runs["runs"]) == 1
    assert runs["runs"][0]["duration_ms"] >= 0


def test_run_now_on_deleted_task_is_refused(env):
    store, _ = env
    created = make_task(store)["task"]
    handle_schedule_feature("control", {"task_id": created["id"], "action": "delete"})
    data = handle_schedule_feature("run_now", {"task_id": created["id"]})
    assert data["success"] is False
    assert data["code"] == "deleted"


def test_unknown_action_lists_allowed(env):
    data = handle_schedule_feature("nope")
    assert data["success"] is False
    assert data["code"] == "unknown_action"
    assert set(data["allowed"]) == set(SCHEDULE_ACTIONS)


def test_router_registration_and_static_mount():
    from butler.core import api

    mounted = [getattr(route, "path", "") for route in api.app.routes]
    assert any(path.startswith("/api/features") for path in mounted)
    # 控制台构建产物入库后应当被挂载（CI 里若未构建则跳过）
    from pathlib import Path

    ui = Path(api.__file__).resolve().parent / "system" / "schedule_ui"
    if ui.is_dir():
        assert "/ui/schedule" in mounted


def test_meta_reports_executor_status(monkeypatch):
    import butler.core.schedule_api as api

    monkeypatch.setattr(api, "_config_get", lambda key, default=None: "agent")
    meta = api.handle_schedule_feature("meta")
    assert meta["executor"]["mode"] == "agent"
    assert isinstance(meta["executor"]["llm_ready"], bool)
    assert "provider" in meta["executor"]


def test_meta_reports_event_executor(monkeypatch):
    import butler.core.schedule_api as api

    def fake_get(key, default=None):
        return "event" if key == "agent.schedule_executor" else default

    monkeypatch.setattr(api, "_config_get", fake_get)
    meta = api.handle_schedule_feature("meta")
    assert meta["executor"] == {"mode": "event", "llm_ready": False, "provider": ""}
