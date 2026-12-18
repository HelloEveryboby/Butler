"""执行型定时任务：策略、落库迁移、浏览器闸门、执行器接线。

不依赖模型：执行器用假 Agent；浏览器用假 worker（真 Chromium 的冒烟测试需要
``BUTLER_BROWSER_TEST=1`` 才跑，避免 CI 上没有浏览器时空转）。
"""

from __future__ import annotations

import os
import sqlite3
import time

import pytest

import butler.core.agent_runtime.browser_tools as browser_mod
from butler.core.cron.agent_executor import AgentTaskExecutor
from butler.core.cron.policy import PolicyViolation, RunContext, TaskPolicy, spend_reason
from butler.core.cron.store import (
    STATUS_DONE,
    STATUS_NEEDS_CONFIRM,
    RunRecord,
    ScheduledTask,
    ScheduleStore,
)


def make_task(**overrides) -> ScheduledTask:
    payload = {
        "id": "task_exec",
        "name": "领限免",
        "prompt": "把 Epic 本周免费游戏领到账户",
        "schedule": {"kind": "weekly", "weekdays": [0], "at": "10:00", "timezone": "Asia/Shanghai"},
        "mode": "new",
        "policy": {},
    }
    payload.update(overrides)
    return ScheduledTask(**payload)


def make_run(task: ScheduledTask) -> RunRecord:
    return RunRecord(id="run_x", task_id=task.id, status="running", started_at=time.time())


# --------------------------------------------------------------------------- #
# 策略
# --------------------------------------------------------------------------- #


def test_domain_allowlist_matches_subdomains_only():
    policy = TaskPolicy(allow_domains=["steampowered.com", "epicgames.com"])
    assert policy.verify_url("https://store.steampowered.com/free") is None
    assert policy.verify_url("https://store.epicgames.com/zh-CN/free-games") is None
    assert policy.verify_url("https://evil-steampowered.com/x") is not None
    assert policy.verify_url("https://example.com/x") is not None
    assert policy.verify_url("file:///etc/passwd") is not None


def test_deny_list_wins_over_allow_list():
    policy = TaskPolicy(allow_domains=["example.com"], deny_domains=["pay.example.com"])
    assert policy.verify_url("https://www.example.com/a") is None
    assert policy.verify_url("https://pay.example.com/a") is not None


def test_spend_actions_are_detected_but_free_ones_pass():
    assert spend_reason("立即购买") is not None
    assert spend_reason("确认支付") is not None
    assert spend_reason("Place order") is not None
    # 免费的领取动作不该被当成花钱
    assert spend_reason("获取") is None
    assert spend_reason("添加到库") is None
    assert spend_reason("免费领取") is None
    assert spend_reason("0 元购买") is None


def test_read_only_blocks_interaction_but_not_reading():
    policy = TaskPolicy(read_only=True)
    assert policy.check_interaction("下一页") is not None
    assert policy.verify_url("https://example.com") is None


def test_allow_spend_opens_the_gate():
    assert TaskPolicy(allow_spend=False).check_interaction("立即购买") is not None
    assert TaskPolicy(allow_spend=True).check_interaction("立即购买") is None


def test_action_budget_stops_runaway_loops():
    ctx = RunContext(policy=TaskPolicy(max_actions=2))
    ctx.charge_action()
    ctx.charge_action()
    with pytest.raises(PolicyViolation):
        ctx.charge_action()


# --------------------------------------------------------------------------- #
# 落库：老库补列、策略与跨次记忆
# --------------------------------------------------------------------------- #


def _legacy_db(path) -> None:
    """造一个升级前的库：没有 policy_json / evidence / schedule_state。"""
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE schedule_tasks (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
            prompt TEXT NOT NULL, schedule_json TEXT NOT NULL,
            timezone TEXT NOT NULL DEFAULT 'Asia/Shanghai',
            mode TEXT NOT NULL DEFAULT 'standalone', session_id TEXT, model TEXT,
            workdir TEXT, worktree INTEGER NOT NULL DEFAULT 0,
            notify_policy TEXT NOT NULL DEFAULT 'important',
            notify_channel TEXT NOT NULL DEFAULT 'desktop',
            enabled INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL,
            updated_at REAL NOT NULL, next_run REAL, last_run REAL, last_status TEXT,
            last_error TEXT, missed_count INTEGER NOT NULL DEFAULT 0,
            deferrals INTEGER NOT NULL DEFAULT 0, deleted INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE schedule_runs (
            id TEXT PRIMARY KEY, task_id TEXT NOT NULL, task_name TEXT NOT NULL DEFAULT '',
            trigger TEXT NOT NULL DEFAULT 'auto', status TEXT NOT NULL, started_at REAL NOT NULL,
            finished_at REAL, duration_ms INTEGER, output TEXT, error TEXT, session_id TEXT,
            missed INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    conn.commit()
    conn.close()


def test_legacy_db_is_migrated_in_place(tmp_path):
    db = tmp_path / "old.db"
    _legacy_db(db)
    store = ScheduleStore(db)
    task = store.create(
        name="每周领限免",
        prompt="去 Epic 领本周免费游戏",
        schedule={"kind": "weekly", "weekdays": [0], "at": "10:00"},
        policy={"allow_domains": ["store.epicgames.com"]},
    )
    assert task.policy["allow_domains"] == ["store.epicgames.com"]
    assert "不花钱" in task.summary()["policy_text"]

    run = store.start_run(task)
    store.finish_run(
        run, status="done", output="领到了", evidence=["https://store.epicgames.com/free-games"]
    )
    again = store.recent_runs(task.id)[0]
    assert again.evidence == ["https://store.epicgames.com/free-games"]


def test_state_roundtrip(tmp_path):
    store = ScheduleStore(tmp_path / "s.db")
    task = store.create(name="t", prompt="p", schedule={"kind": "daily", "at": "09:00"})
    assert store.state_get(task.id, "week") is None
    store.state_set(task.id, "week", {"claimed": ["game-a"]})
    assert store.state_get(task.id, "week")["claimed"] == ["game-a"]
    assert store.state_items(task.id)["week"]["claimed"] == ["game-a"]
    assert store.state_delete(task.id, "week") is True
    assert store.state_items(task.id) == {}


# --------------------------------------------------------------------------- #
# 浏览器闸门（假 worker，不启动真浏览器）
# --------------------------------------------------------------------------- #


class FakeWorker:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def call(self, op, **params):
        self.calls.append((op, params))
        return {"content": f"{op} ok", "url": params.get("url", "")}


@pytest.fixture()
def fake_worker(monkeypatch):
    worker = FakeWorker()
    monkeypatch.setattr(browser_mod, "_get_worker", lambda: worker)
    return worker


def test_browser_blocked_click_is_recorded_and_not_executed(fake_worker):
    ctx = RunContext(task_id="t", policy=TaskPolicy())
    result = browser_mod._run_browser({"action": "click", "text": "立即购买"}, ctx)
    assert result["success"] is False
    assert result["metadata"]["needs_confirmation"] is True
    assert ctx.blocked  # 留给执行器落成"需确认"
    assert fake_worker.calls == []  # 根本没下发到浏览器


def test_browser_free_click_runs(fake_worker):
    ctx = RunContext(task_id="t", policy=TaskPolicy())
    result = browser_mod._run_browser({"action": "click", "text": "添加到库"}, ctx)
    assert result["success"] is True
    assert fake_worker.calls[0][0] == "click"
    assert ctx.actions == 1


def test_browser_domain_gate_blocks_other_sites(fake_worker):
    ctx = RunContext(task_id="t", policy=TaskPolicy(allow_domains=["store.epicgames.com"]))
    ok = browser_mod._run_browser(
        {"action": "open", "url": "https://store.epicgames.com/free-games"}, ctx
    )
    assert ok["success"] is True
    blocked = browser_mod._run_browser({"action": "open", "url": "https://example.com"}, ctx)
    assert blocked["success"] is False
    assert blocked["metadata"]["needs_confirmation"] is True


def test_browser_without_policy_context_is_unrestricted(fake_worker):
    result = browser_mod._run_browser({"action": "open", "url": "https://example.com"})
    assert result["success"] is True


# --------------------------------------------------------------------------- #
# 执行器接线
# --------------------------------------------------------------------------- #


class FakeAgent:
    def __init__(self, *, report="做完了", status="completed", blocked=None, factory_kwargs=None):
        self.report = report
        self.status = status
        self.blocked = blocked or []
        self.factory_kwargs = factory_kwargs
        self._runtime = type("R", (), {"session_id": "sess-1"})()

    def run_task(self, prompt, session_id=None, resume=False):
        from butler.core.cron import policy as policy_mod

        ctx = policy_mod.current()
        if ctx is not None and self.blocked:
            for reason in self.blocked:
                ctx.record_block(reason)
        return {"status": self.status, "report": self.report, "stop_reason": "end_turn", "turns": 3}


def test_executor_injects_policy_and_brief():
    seen = {}

    def factory(**kwargs):
        seen.update(kwargs)
        return FakeAgent()

    task = make_task(policy={"allow_domains": ["store.epicgames.com"], "allow_spend": False})
    result = AgentTaskExecutor(agent_factory=factory)(task, make_run(task))

    assert result.status == STATUS_DONE
    ctx = seen["policy_context"]
    assert ctx.task_id == "task_exec"
    assert ctx.policy.allow_domains == ("store.epicgames.com",)
    assert "定时任务模式" in seen["system_prompt_suffix"]
    assert "allow_spend" in seen["system_prompt_suffix"] or "不花钱" in seen["system_prompt_suffix"]


def test_executor_maps_blocked_run_to_needs_confirmation():
    blocked = ["「立即购买」看起来是要花钱/下单的动作"]
    factory = lambda **kw: FakeAgent(blocked=blocked)  # noqa: E731
    task = make_task()
    result = AgentTaskExecutor(agent_factory=factory)(task, make_run(task))

    assert result.status == STATUS_NEEDS_CONFIRM
    assert "【需确认】" in result.output
    assert result.error.startswith("「立即购买」")


def test_executor_extracts_evidence_from_report():
    report = (
        "结论：已领取 2 款。\n"
        "证据：https://store.epicgames.com/zh-CN/free-games 与 "
        "https://store.steampowered.com/app/1/，以及截图 data/browser/shots/a.png"
    )
    factory = lambda **kw: FakeAgent(report=report)  # noqa: E731
    task = make_task()
    result = AgentTaskExecutor(agent_factory=factory)(task, make_run(task))

    assert result.evidence == [
        "https://store.epicgames.com/zh-CN/free-games",
        "https://store.steampowered.com/app/1/",
    ]


def test_executor_does_not_invent_success_on_incomplete():
    factory = lambda **kw: FakeAgent(status="incomplete")  # noqa: E731
    task = make_task()
    result = AgentTaskExecutor(agent_factory=factory)(task, make_run(task))
    assert result.status == "failed"
    assert "未收敛" in result.error


# --------------------------------------------------------------------------- #
# 真浏览器冒烟（可选）：BUTLER_BROWSER_TEST=1 才跑
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(os.environ.get("BUTLER_BROWSER_TEST") != "1", reason="需要本地 Chromium")
def test_real_browser_click_updates_page(tmp_path, monkeypatch):
    page = tmp_path / "page.html"
    page.write_text(
        '<!doctype html><meta charset="utf-8"><title>t</title>'
        "<p id=\"m\">未领取</p><button onclick=\"document.getElementById('m').innerText='已加入库'\">添加到库</button>",
        encoding="utf-8",
    )
    browser_mod.reset_session()
    try:
        opened = browser_mod._run_browser({"action": "open", "url": page.as_uri()})
        # file:// 在交互式（无策略）下允许；这里验证的是页面能开、能点
        assert opened["success"] is True, opened
        snap = browser_mod._run_browser({"action": "snapshot"})
        assert "添加到库" in snap["content"]
        clicked = browser_mod._run_browser({"action": "click", "ref": "e0"})
        assert clicked["success"] is True, clicked
        text = browser_mod._run_browser({"action": "text"})
        assert "已加入库" in text["content"]
    finally:
        browser_mod.reset_session()
