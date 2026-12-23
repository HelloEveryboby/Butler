"""面板接口的契约测试：账本、确认队列、五个页面的分发与鉴权。

这些测试不碰真实模型、不碰仓库里的 data 目录：
账本与确认队列都通过环境变量指到 tmp_path，定时任务用桩替换。
"""

from __future__ import annotations

import threading
import time

import pytest

from butler.core import ui_api, ui_confirm, usage_ledger

# ── 账本 ────────────────────────────────────────────────────────────


def _detail(prompt: int = 100, completion: int = 50, model: str = "deepseek-chat") -> dict:
    return {
        "model": model,
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "cached_tokens": 0,
        "reasoning_tokens": 0,
        "estimated": False,
    }


def test_ledger_records_priced_and_unpriced(monkeypatch, tmp_path):
    monkeypatch.setenv("BUTLER_USAGE_DB", str(tmp_path / "ledger.db"))

    assert usage_ledger.record_call(
        _detail(),
        {"priced": True, "currency": "CNY", "total": 0.012, "price_source": "official"},
        session_id="s1",
        task="整理下载文件夹",
    )
    assert usage_ledger.record_call(
        _detail(model="private-model"),
        {"priced": False, "currency": "", "total": 0.0},
        task="本地模型任务",
    )

    data = usage_ledger.summary(days=7)
    assert data["empty"] is False
    assert data["today"]["calls"] == 2
    assert data["today"]["tokens"] == 300
    # 未定价的那次不能算成 0 元，只能进 unpriced_calls
    assert data["today"]["priced_calls"] == 1
    assert data["today"]["unpriced_calls"] == 1
    assert data["today"]["cost"] == [{"currency": "CNY", "total": 0.012}]
    assert [row["model"] for row in data["by_model"]][0] in {"deepseek-chat", "private-model"}


def test_ledger_survives_broken_path(monkeypatch, tmp_path):
    """写不进去时返回 False，不抛异常——不能因为记账把对话搞断。"""
    monkeypatch.setenv("BUTLER_USAGE_DB", str(tmp_path / "no_such_dir" / "x" / "ledger.db"))
    (tmp_path / "no_such_dir").write_text("我是文件，不是目录", encoding="utf-8")
    assert usage_ledger.record_call(_detail(), {"priced": False}) is False
    # 汇总也要能在坏路径下返回空结构
    assert usage_ledger.summary()["empty"] is True


# ── 确认队列 ────────────────────────────────────────────────────────


def test_confirm_timeout_denies(monkeypatch, tmp_path):
    monkeypatch.setenv("BUTLER_UI_DB", str(tmp_path / "pending.db"))
    started = time.time()
    approved = ui_confirm.request("bash", {"command": "rm -rf build"}, timeout_s=1.0)
    assert approved is False
    assert time.time() - started >= 1.0
    assert ui_confirm.list_open() == []


def test_confirm_approve_unblocks_waiter(monkeypatch, tmp_path):
    monkeypatch.setenv("BUTLER_UI_DB", str(tmp_path / "pending.db"))
    result: dict[str, bool] = {}

    def waiter() -> None:
        result["approved"] = ui_confirm.request(
            "write", {"path": "/tmp/a.txt"}, timeout_s=10, job_id="job_1"
        )

    thread = threading.Thread(target=waiter)
    thread.start()

    deadline = time.time() + 3
    action_id = ""
    while time.time() < deadline:
        open_items = ui_confirm.list_open()
        if open_items:
            action_id = open_items[0]["id"]
            break
        time.sleep(0.05)

    assert action_id, "确认卡没有出现在队列里"
    assert ui_confirm.summarize("write", {"path": "/tmp/a.txt"}).startswith("改写文件")
    decided = ui_confirm.decide(action_id, True, "在测试里点允许")
    assert decided["success"] is True

    thread.join(timeout=5)
    assert result.get("approved") is True
    assert ui_confirm.get(action_id)["status"] == "approved"


# ── 分发 ────────────────────────────────────────────────────────────


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("BUTLER_USAGE_DB", str(tmp_path / "ledger.db"))
    monkeypatch.setenv("BUTLER_UI_DB", str(tmp_path / "pending.db"))
    # 不读取真实 data/checkpoints、内存作业或确认队列，测试保持完全隔离
    from butler.core import ui_chat
    from butler.core.agent_runtime import checkpoints

    monkeypatch.setattr(ui_chat, "recent", lambda limit=10: [])
    monkeypatch.setattr(ui_confirm, "recent", lambda limit=10: [])

    class _EmptyStore:
        def turns(self, limit=40):
            return []

    monkeypatch.setattr(checkpoints, "get_checkpoint_store", lambda: _EmptyStore())
    # 定时任务用桩，避免依赖真实 data/scheduled_tasks.db
    monkeypatch.setattr(
        ui_api,
        "_schedule_snapshot",
        lambda since, limit=60: {"store": None, "tasks": [], "runs": []},
    )
    return tmp_path


def test_bootstrap_shape(isolated):
    data = ui_api.handle_ui_feature("bootstrap")
    assert data["success"] is True
    assert data["screens"][0]["id"] == "today"
    assert len(data["examples"]) >= 3
    assert "confirm_enabled" in data["permission"]
    assert set(data["paths"]) == {"memory", "data"}


def test_today_empty_but_honest(isolated):
    data = ui_api.handle_ui_feature("today")
    assert data["success"] is True
    assert data["empty"] is True
    assert data["done"] == [] and data["waiting"] == []
    assert data["cost"]["today"] == []
    assert "date" in data and "weekday" in data


def test_activity_and_billing_empty(isolated):
    activity = ui_api.handle_ui_feature("activity", {"limit": 10})
    assert activity["success"] is True
    assert activity["empty"] is True

    billing = ui_api.handle_ui_feature("billing", {"days": 7})
    assert billing["success"] is True
    assert billing["empty"] is True
    assert billing["hint"]

    assert usage_ledger.record_call(_detail(), {"priced": True, "currency": "CNY", "total": 0.5})
    billing2 = ui_api.handle_ui_feature("billing", {"days": 7})
    assert billing2["empty"] is False
    assert billing2["month"]["cost"] == [{"currency": "CNY", "total": 0.5}]


def test_unknown_action_returns_code(isolated):
    data = ui_api.handle_ui_feature("nope")
    assert data["success"] is False
    assert data["code"] == "unknown_action"


def test_memory_list_and_forget(monkeypatch, tmp_path, isolated):
    from butler.core.agent_memory import AgentMemory

    memory = AgentMemory(
        db_path=str(tmp_path / "memory.db"),
        markdown_path=str(tmp_path / "MEMORY.md"),
    )
    monkeypatch.setattr(ui_api, "_memory", lambda: (memory, tmp_path))

    memory.remember(
        "整理下载文件夹", "把 12 个文件按类型分好，删了 3 个重复", "completed", ["read", "write"]
    )

    listed = ui_api.handle_ui_feature("memory/list")
    assert listed["success"] is True
    assert listed["stats"]["count"] == 1
    item_id = listed["items"][0]["id"]

    deleted = ui_api.handle_ui_feature("memory/delete", {"id": item_id})
    assert deleted["success"] is True
    assert ui_api.handle_ui_feature("memory/list")["stats"]["count"] == 0
    # 再删一次要明确报 not_found，而不是假装成功
    again = ui_api.handle_ui_feature("memory/delete", {"id": item_id})
    assert again["success"] is False and again["code"] == "not_found"

    exported = ui_api.handle_ui_feature("memory/export")
    assert exported["filename"].startswith("butler-memory-")


def test_approvals_respond_unknown(isolated):
    data = ui_api.handle_ui_feature("approvals/respond", {"id": "pa_missing", "approved": True})
    assert data["success"] is False
    assert data["code"] == "not_found"


def test_rewind_preview_requires_confirm(monkeypatch, isolated):
    seen: list[tuple] = []

    class FakeStore:
        def list_edits(self, turn=None, limit=100, session_id=None):
            seen.append(("list", turn, session_id))

            class Record:
                path = "/tmp/demo/a.txt"

            return [Record()]

        def rewind(self, turn, session_id=None):
            seen.append(("rewind", turn, session_id))
            return ["/tmp/demo/a.txt"]

    monkeypatch.setattr(
        "butler.core.agent_runtime.checkpoints.get_checkpoint_store",
        lambda: FakeStore(),
    )
    preview = ui_api.handle_ui_feature("activity/rewind", {"turn": 2, "session_id": "web-abc"})
    assert preview["success"] is True
    assert preview["preview"] is True
    assert preview["count"] == 1
    # 会话必须透传到检查点：否则会把别的作业同一轮次一起撤掉
    assert seen[0] == ("list", 2, "web-abc")

    confirmed = ui_api.handle_ui_feature(
        "activity/rewind", {"turn": 2, "confirm": True, "session_id": "web-abc"}
    )
    assert confirmed["success"] is True
    assert confirmed["preview"] is False
    assert confirmed["touched"] == ["/tmp/demo/a.txt"]
    assert seen[-1] == ("rewind", 2, "web-abc")


# ── HTTP 层与鉴权 ───────────────────────────────────────────────────


def test_http_requires_bearer_token(monkeypatch, isolated):
    from fastapi.testclient import TestClient

    from butler.core.api import app

    monkeypatch.setenv("BUTLER_API_TOKEN", "test-token-123")
    client = TestClient(app)

    unauthorized = client.post("/api/features/ui/bootstrap", json={})
    assert unauthorized.status_code in (401, 403)

    ok = client.post(
        "/api/features/ui/bootstrap",
        json={},
        headers={"Authorization": "Bearer test-token-123"},
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["success"] is True
    assert [s["id"] for s in body["screens"]][:1] == ["today"]


def test_panel_is_served_without_inline_assets():
    from pathlib import Path

    panel = Path("butler/core/system/ui_app/index.html")
    if not panel.exists():
        pytest.skip("还没构建前端产物（web: bun run scripts/build.mjs）")
    html = panel.read_text(encoding="utf-8")
    assert "./app.js" in html
    assert "<script>" not in html
    assert " style=" not in html


def test_api_token_file_is_private_and_reused(monkeypatch, tmp_path):
    from butler.core import api_token

    target = tmp_path / "api_token"
    monkeypatch.delenv("BUTLER_API_TOKEN", raising=False)
    monkeypatch.setattr(api_token, "TOKEN_FILE", target)
    monkeypatch.setattr(api_token, "_from_vault", lambda: None)

    first = api_token.ensure_api_token()
    assert first and target.read_text(encoding="utf-8") == first
    assert (target.stat().st_mode & 0o777) == 0o600
    assert api_token.ensure_api_token() == first  # 不重生成

    new = api_token.ensure_api_token(refresh=True)
    assert new != first
    assert api_token.read_api_token() == new


def test_open_base_url_rewrites_wildcard_host():
    from butler.cli.open_cmd import _base_url

    assert _base_url({"host": "0.0.0.0", "port": 5001, "use_ssl": False}) == "http://127.0.0.1:5001"
    assert (
        _base_url({"host": "127.0.0.1", "port": 8443, "use_ssl": True}) == "https://127.0.0.1:8443"
    )


def test_root_redirects_to_panel_and_static_assets_served():
    from fastapi.testclient import TestClient

    from butler.core.api import app

    client = TestClient(app, follow_redirects=False)
    root = client.get("/")
    assert root.status_code in (302, 307)
    assert root.headers["location"].endswith("/ui/app/")

    page = client.get("/ui/app/")
    if page.status_code == 404:
        pytest.skip("还没构建前端产物")
    assert page.status_code == 200
    js = client.get("/ui/app/app.js")
    assert js.status_code == 200
    assert "text/javascript" in js.headers.get("content-type", "")


def test_http_accepts_slashed_actions(monkeypatch):
    """动作名带斜杠（activity/diff、memory/list、chat/start）走真实路由也要命中。"""
    from fastapi.testclient import TestClient

    from butler.core.api import app

    monkeypatch.setenv("BUTLER_API_TOKEN", "test-token-123")
    client = TestClient(app)
    headers = {"Authorization": "Bearer test-token-123"}

    for action in ("memory/list", "activity", "approvals/list", "billing"):
        response = client.post(f"/api/features/ui/{action}", json={}, headers=headers)
        assert response.status_code == 200, action
        assert response.json()["success"] is True, action

    unknown = client.post("/api/features/ui/nope", json={}, headers=headers).json()
    assert unknown["success"] is False and unknown["code"] == "unknown_action"
