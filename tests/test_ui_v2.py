"""面板 V2 的用例：面板内配模型、上手清单、风险分级、会话级撤回、定时任务。

这些测试刻意只碰临时目录（.env / 检查点库 / 定时任务库），不会动到真实的
``data/``：页面在用户机器上跑，测试不该改他的任务和记忆。
"""

from __future__ import annotations

import json

import pytest


@pytest.fixture()
def clean_env(monkeypatch, tmp_path):
    """清掉所有服务商 key，并把 .env 指到临时文件。"""
    from butler.core.config_model import PROVIDER_DEFAULTS

    for spec in PROVIDER_DEFAULTS.values():
        monkeypatch.delenv(str(spec.get("key_env") or ""), raising=False)
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.delenv("MODEL_NAME", raising=False)

    env_file = tmp_path / ".env"
    monkeypatch.setenv("BUTLER_ENV_FILE", str(env_file))
    return env_file


# ── 面板内配模型 ────────────────────────────────────────────────────


def test_save_llm_writes_env_masks_key(clean_env):
    from butler.core import ui_api

    result = ui_api.handle_ui_feature(
        "settings/llm/save",
        {"provider": "deepseek", "key": "sk-test-1234567890abcdef", "model": "deepseek-chat"},
    )
    assert result["success"] is True
    text = clean_env.read_text(encoding="utf-8")
    assert "DEEPSEEK_API_KEY" in text and "sk-test-1234567890abcdef" in text
    assert "AI_PROVIDER" in text and "deepseek" in text
    # 回给页面的只有提示，不是原文
    payload = json.dumps(result, ensure_ascii=False)
    assert "sk-test-1234567890abcdef" not in payload
    assert result["status"]["configured"] is True
    assert result["status"]["key_hint"].endswith("cdef")
    assert any(item["id"] == "llm" and item["done"] for item in result["checklist"])


def test_save_llm_rejects_unknown_provider_and_short_key(clean_env):
    from butler.core import ui_api

    bad = ui_api.handle_ui_feature(
        "settings/llm/save", {"provider": "nope", "key": "sk-1234567890"}
    )
    assert bad["success"] is False and bad["code"] == "bad_provider"

    short = ui_api.handle_ui_feature("settings/llm/save", {"provider": "deepseek", "key": "sk-1"})
    assert short["success"] is False and short["code"] == "short_key"
    assert not clean_env.exists()


def test_clear_llm_removes_key(clean_env):
    from butler.core import ui_api

    ui_api.handle_ui_feature(
        "settings/llm/save", {"provider": "deepseek", "key": "sk-test-1234567890"}
    )
    cleared = ui_api.handle_ui_feature("settings/llm/clear", {"provider": "deepseek"})
    assert cleared["success"] is True
    assert cleared["status"]["configured"] is False


def test_bootstrap_and_onboarding_share_checklist(clean_env):
    from butler.core import ui_api

    boot = ui_api.handle_ui_feature("bootstrap", {})
    assert boot["success"] is True
    onboarding = boot["onboarding"]
    assert onboarding["total"] == len(onboarding["items"]) == 5
    assert onboarding["complete"] is False
    assert {item["id"] for item in onboarding["items"]} >= {
        "llm",
        "confirm",
        "budget",
        "first",
        "schedule",
    }

    again = ui_api.handle_ui_feature("onboarding", {})
    assert again["done"] == onboarding["done"]


def test_http_settings_never_leaks_key(clean_env, monkeypatch):
    from fastapi.testclient import TestClient

    from butler.core.api import app

    monkeypatch.setenv("BUTLER_API_TOKEN", "tk-v2")
    client = TestClient(app)
    headers = {"Authorization": "Bearer tk-v2"}
    saved = client.post(
        "/api/features/ui/settings/llm/save",
        json={"provider": "deepseek", "key": "sk-very-secret-abcdef"},
        headers=headers,
    )
    assert saved.status_code == 200
    assert "sk-very-secret-abcdef" not in saved.text

    status = client.post("/api/features/ui/settings/llm", json={}, headers=headers)
    assert status.status_code == 200
    assert "sk-very-secret-abcdef" not in status.text


# ── 确认卡的风险分级 ────────────────────────────────────────────────


def test_risk_of_maps_consequences():
    from butler.core.ui_confirm import risk_of

    assert risk_of("read", {"path": "/tmp/a"})["risk"] == "read"
    assert risk_of("write", {"path": "/tmp/a"})["risk"] == "write"
    assert risk_of("bash", {"command": "ls -la"})["risk"] == "exec"
    assert "高危" in risk_of("bash", {"command": "sudo rm -rf /"})["why"]
    assert risk_of("delete", {"path": "/tmp/a"})["risk"] == "delete"
    assert risk_of("http_request", {"url": "https://example.com"})["risk"] == "network"
    assert risk_of("pay_order", {"amount": 20})["risk"] == "spend"


def test_approval_item_carries_risk():
    from butler.core import ui_api

    item = ui_api._approval_item(
        {
            "id": "pa_1",
            "created_at": 1,
            "tool": "write",
            "summary": "改写文件：/tmp/a.txt",
            "status": "pending",
            "arguments": {"path": "/tmp/a.txt"},
            "risk": "write",
            "risk_label": "会改写文件",
            "why": "会写入磁盘。",
        }
    )
    assert item["risk"] == "write"
    assert item["risk_label"] == "会改写文件"
    assert item["why"] == "会写入磁盘。"


# ── 会话级撤回：不能把别的作业一起撤了 ──────────────────────────────


def test_rewind_is_scoped_to_session(tmp_path):
    from butler.core.agent_runtime.checkpoints import CheckpointStore

    store = CheckpointStore(db_path=tmp_path / "cp.db", blob_dir=tmp_path / "blobs")
    file_a = tmp_path / "a.txt"
    file_b = tmp_path / "b.txt"
    file_a.write_text("A-original", encoding="utf-8")
    file_b.write_text("B-original", encoding="utf-8")

    store.record_before(file_a, tool="write", session_id="sess-A", turn=1)
    store.record_before(file_b, tool="write", session_id="sess-B", turn=1)

    file_a.write_text("A-changed", encoding="utf-8")
    file_b.write_text("B-changed", encoding="utf-8")

    touched = store.rewind(turn=1, session_id="sess-A")
    assert touched == [str(file_a)]
    assert file_a.read_text(encoding="utf-8") == "A-original"
    # 同名轮次的另一个会话必须原封不动
    assert file_b.read_text(encoding="utf-8") == "B-changed"


def test_chat_poll_reports_session_turns(monkeypatch):
    from butler.core import ui_chat

    class FakeStore:
        def turns(self, session_id=None, limit=20):
            assert session_id == "web-demo"
            return [
                {
                    "turn": 1,
                    "files": 2,
                    "edits": 2,
                    "paths": ["/tmp/a", "/tmp/b"],
                    "at": "10:00:00",
                },
                {"turn": 2, "files": 1, "edits": 1, "paths": ["/tmp/c"], "at": "10:01:00"},
            ]

    monkeypatch.setattr(
        "butler.core.agent_runtime.checkpoints.get_checkpoint_store",
        lambda: FakeStore(),
    )
    job = ui_chat.ChatJob(id="job_demo", text="整理文件", session_id="web-demo")
    job.status = "done"
    ui_chat._jobs[job.id] = job
    try:
        data = ui_chat.poll("job_demo")
    finally:
        ui_chat._jobs.pop(job.id, None)
        ui_chat._order[:] = [job_id for job_id in ui_chat._order if job_id != "job_demo"]

    assert data["success"] is True
    assert len(data["job"]["turns"]) == 2
    assert data["job"]["changed_files"] == 3


# ── 定时任务：面板能建、能停、能删 ──────────────────────────────────


@pytest.fixture()
def temp_schedule_store(monkeypatch, tmp_path):
    from butler.core.cron.store import ScheduleStore

    store = ScheduleStore(tmp_path / "schedule.db")
    monkeypatch.setattr("butler.core.cron.get_store", lambda: store)
    return store


def test_schedule_create_list_pause_delete(temp_schedule_store):
    from butler.core.schedule_api import handle_schedule_feature

    created = handle_schedule_feature(
        "create",
        {
            "name": "早上理下载夹",
            "prompt": "把下载文件夹按类型分好，先给清单。",
            "kind": "daily",
            "at": "08:30",
            "timezone": "Asia/Shanghai",
            "mode": "standalone",
            "notify_policy": "important",
        },
    )
    assert created["success"] is True, created
    task_id = created["task"]["id"]
    assert created["task"]["next_run"] is not None
    assert "08:30" in (created["task"]["plan"] or "") or created["task"]["plan"]

    listed = handle_schedule_feature("list", {})
    assert [task["id"] for task in listed["tasks"]] == [task_id]

    paused = handle_schedule_feature("control", {"task_id": task_id, "action": "pause"})
    assert paused["task"]["enabled"] is False

    resumed = handle_schedule_feature("control", {"task_id": task_id, "action": "resume"})
    assert resumed["task"]["enabled"] is True

    deleted = handle_schedule_feature("control", {"task_id": task_id, "action": "delete"})
    assert deleted["success"] is True
    assert handle_schedule_feature("list", {})["tasks"] == []


def test_schedule_create_rejects_bad_plan(temp_schedule_store):
    from butler.core.schedule_api import handle_schedule_feature

    bad = handle_schedule_feature(
        "create",
        {"name": "坏计划", "prompt": "x", "kind": "weekly", "at": "09:00", "weekdays": [9]},
    )
    assert bad["success"] is False
    assert bad["code"] == "bad_weekdays"
