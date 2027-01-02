"""客户端壳层接口：about / search / notifications / feedback / session。"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from butler.core import ui_api, ui_confirm


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("BUTLER_USAGE_DB", str(tmp_path / "ledger.db"))
    monkeypatch.setenv("BUTLER_UI_DB", str(tmp_path / "pending.db"))
    from butler.core import ui_chat
    from butler.core.agent_runtime import checkpoints

    monkeypatch.setattr(ui_chat, "recent", lambda limit=10: [])
    monkeypatch.setattr(ui_confirm, "recent", lambda limit=10: [])
    monkeypatch.setattr(ui_api, "_data_dir", lambda: tmp_path)
    monkeypatch.setattr(ui_api, "_schedule_snapshot", lambda since, limit=60: {"store": None, "tasks": [], "runs": []})
    return tmp_path


def test_about_has_version_build_and_changelog(isolated):
    data = ui_api.handle_ui_feature("about")
    assert data["success"] is True
    assert data["name"] == "Butler"
    assert data["version"] and data["version"] != "unknown"
    assert "commit" in data["build"]
    assert data["data_dir"] == str(isolated)
    assert data["license"] == "MIT"
    assert data["links"]["repo"].startswith("https://github.com/")
    assert any(entry["version"] == data["version"] for entry in data["changelog"])


def test_search_empty_query_returns_nothing(isolated):
    data = ui_api.handle_ui_feature("search", {"query": "   "})
    assert data["success"] is True
    assert data["total"] == 0 and data["groups"] == []


def test_search_groups_memory_activity_and_tasks(monkeypatch, isolated):
    class FakeMemory:
        def items(self, query="", limit=80):
            rows = [
                {"id": 7, "task": "整理下载文件夹", "summary": "按类型归档", "tools": [], "status": "done", "created_at": 1},
                {"id": 8, "task": "换轮胎", "summary": "无关", "tools": [], "status": "done", "created_at": 2},
            ]
            return [row for row in rows if query in row["task"] or query in row["summary"]]

    monkeypatch.setattr(ui_api, "_memory", lambda: (FakeMemory(), Path(isolated)))
    monkeypatch.setattr(
        ui_api,
        "_activity",
        lambda payload: {
            "items": [
                {"kind": "run", "ref": "r1", "title": "整理下载", "detail": "移了 3 个文件", "status": "done"},
                {"kind": "run", "ref": "r2", "title": "写周报", "detail": "无关", "status": "done"},
            ]
        },
    )
    task = SimpleNamespace(
        id="t1", name="每日整理下载", deleted=False, enabled=True,
        summary=lambda: {"plan": "把下载目录按月份整理"},
    )
    monkeypatch.setattr(ui_api, "_schedule_snapshot", lambda since, limit=60: {"store": None, "tasks": [task], "runs": []})
    monkeypatch.setattr(ui_api, "_software_list", lambda payload: {"items": []})

    data = ui_api.handle_ui_feature("search", {"query": "下载"})
    assert data["success"] is True
    ids = [group["id"] for group in data["groups"]]
    assert ids == ["memory", "activity", "schedule"]
    assert data["total"] == 3
    assert data["groups"][1]["items"][0]["zone"] == "activity"


def test_notifications_aggregate_approval_task_and_setup(monkeypatch, isolated):
    monkeypatch.setattr(
        ui_confirm,
        "list_open",
        lambda limit=20: [
            {"id": "a1", "created_at": 100.0, "summary": "删除临时文件", "why": "会删文件", "tool": "rm"}
        ],
    )
    failed = SimpleNamespace(
        id="t1", name="午间资讯", deleted=False, enabled=True,
        last_status="failed", last_error="模型超时", last_run=200.0,
    )
    monkeypatch.setattr(ui_api, "_schedule_snapshot", lambda since, limit=60: {"store": None, "tasks": [failed], "runs": []})
    monkeypatch.setattr(ui_api, "_llm_status", lambda: {"configured": False})

    data = ui_api.handle_ui_feature("notifications")
    assert data["success"] is True
    kinds = [item["kind"] for item in data["items"]]
    assert kinds == ["setup", "task", "approval"]
    assert data["count"] == 3


def test_feedback_writes_local_jsonl(isolated):
    empty = ui_api.handle_ui_feature("feedback", {"message": " "})
    assert empty["success"] is False and empty["code"] == "bad_request"
    too_long = ui_api.handle_ui_feature("feedback", {"message": "x" * 4001})
    assert too_long["success"] is False

    res = ui_api.handle_ui_feature("feedback", {"category": "idea", "message": "希望语速条能再长一点", "page": "settings"})
    assert res["success"] is True
    path = Path(res["path"])
    assert path.parent == isolated
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["category"] == "idea"
    assert record["message"].startswith("希望语速条")
    assert record["id"] == res["id"]


def test_session_upserts_recent_client(isolated):
    first = ui_api.handle_ui_feature("session", {"client": {"id": "c1", "ua": "UA/1", "platform": "Linux", "screen": "1440x900"}})
    assert first["success"] is True
    assert first["hostname"]
    assert len(first["sessions"]) == 1
    assert first["sessions"][0]["first_seen"] == first["sessions"][0]["last_seen"]

    again = ui_api.handle_ui_feature("session", {"client": {"id": "c1", "ua": "UA/2", "platform": "Linux", "screen": "390x844"}})
    assert len(again["sessions"]) == 1
    assert again["sessions"][0]["ua"] == "UA/2"
    assert again["sessions"][0]["first_seen"] <= again["sessions"][0]["last_seen"]

    other = ui_api.handle_ui_feature("session", {"client": {"id": "c2", "ua": "UA/3"}})
    assert [item["id"] for item in other["sessions"]] == ["c2", "c1"]

    # 不带 client 只读，不写文件
    plain = ui_api.handle_ui_feature("session")
    assert plain["success"] is True
    assert (isolated / "ui_sessions.json").exists()
