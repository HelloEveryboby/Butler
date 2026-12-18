"""固定步骤（recipe）：从一次跑通里抽步骤与校验词，命中就不叫模型。

浏览器一律用假 worker（不启动真 Chromium）；模型一律是假 Agent。
"""

from __future__ import annotations

import time

import pytest

import butler.core.agent_runtime.browser_tools as browser_mod
import butler.core.cron.store as store_mod
from butler.core.cron.agent_executor import AgentTaskExecutor
from butler.core.cron.recipe import RecipeExecutor, derive_recipe
from butler.core.cron.runner import ExecResult
from butler.core.cron.store import RunRecord, ScheduledTask, ScheduleStore

SNAP = (
    "标题：限免\nURL：http://127.0.0.1:8765/page.html\n\n"
    "页面文字：\n限时免费\n\n还没领取\n\n可操作元素（2 个，点击用 ref）：\n"
    "- e0 button '添加到库'\n- e1 button '立即购买'"
)


def trace_success() -> list[dict]:
    return [
        {
            "action": "open",
            "arguments": {"url": "http://127.0.0.1:8765/page.html"},
            "ok": True,
            "content": "已打开",
            "label": "",
        },
        {"action": "snapshot", "arguments": {}, "ok": True, "content": SNAP, "label": ""},
        {
            "action": "click",
            "arguments": {"ref": "e0"},
            "ok": True,
            "content": "已点击",
            "label": "添加到库",
        },
        {
            "action": "text",
            "arguments": {},
            "ok": True,
            "content": "URL：u\n\n限时免费\n\n已加入库\n\n添加到库 下一款 立即购买",
            "label": "",
        },
    ]


def make_task(**overrides) -> ScheduledTask:
    payload = {
        "id": "task_recipe",
        "name": "领限免",
        "prompt": "去领免费的",
        "schedule": {"kind": "daily", "at": "09:00", "timezone": "Asia/Shanghai"},
        "mode": "new",
        "policy": {"allow_domains": ["127.0.0.1"]},
    }
    payload.update(overrides)
    return ScheduledTask(**payload)


def make_run() -> RunRecord:
    return RunRecord(id="run_r", task_id="task_recipe", status="running", started_at=time.time())


class FakeWorker:
    def __init__(self, page_text="已加入库"):
        self.page_text = page_text
        self.calls = []

    def call(self, op, **params):
        self.calls.append((op, params))
        if op == "text":
            return {"content": self.page_text}
        return {"content": f"{op} ok"}


@pytest.fixture()
def worker(monkeypatch):
    fake = FakeWorker()
    monkeypatch.setattr(browser_mod, "_get_worker", lambda: fake)
    return fake


@pytest.fixture()
def store(tmp_path, monkeypatch):
    s = ScheduleStore(tmp_path / "recipe.db")
    monkeypatch.setattr(store_mod, "get_store", lambda: s)
    return s


# --------------------------------------------------------------------------- #
# 抽取
# --------------------------------------------------------------------------- #


def test_derive_prefers_readable_label_over_ref():
    steps, expect = derive_recipe(trace_success())
    assert steps == [
        {"action": "open", "url": "http://127.0.0.1:8765/page.html"},
        {"action": "click", "text": "添加到库"},
    ]
    assert expect == ["已加入库"]


def test_derive_needs_before_snapshot():
    trace = [item for item in trace_success() if item["action"] != "snapshot"]
    steps, expect = derive_recipe(trace)
    assert steps  # 步骤还是能抽出来
    assert expect == []  # 但没法判断"什么算成功"，所以不存


def test_derive_ignores_failed_or_non_browser_steps():
    trace = trace_success() + [
        {
            "action": "click",
            "arguments": {"text": "立即购买"},
            "ok": False,
            "content": "被拦",
            "label": "",
        },
    ]
    steps, _ = derive_recipe(trace)
    assert all(step.get("text") != "立即购买" for step in steps)


# --------------------------------------------------------------------------- #
# 落库
# --------------------------------------------------------------------------- #


def test_recipe_store_roundtrip(store):
    with pytest.raises(ValueError):
        store.recipe_save("t", [{"action": "open", "url": "http://x"}], [])
    recipe = store.recipe_save("t", [{"action": "open", "url": "http://x"}], ["已加入库"])
    assert recipe.version == 1
    again = store.recipe_get("t")
    assert again.expect == ["已加入库"] and again.enabled is True

    store.recipe_feedback("t", ok=True)
    store.recipe_feedback("t", ok=False)
    assert (store.recipe_get("t").success_count, store.recipe_get("t").fail_count) == (1, 1)

    assert store.recipe_set_enabled("t", False) is True
    assert store.recipe_get("t").enabled is False
    assert store.recipe_set_expect("t", ["已拥有"]) is True
    assert store.recipe_get("t").expect == ["已拥有"]
    assert store.recipe_get("t").enabled is True
    assert store.recipe_clear("t") is True
    assert store.recipe_get("t") is None


def test_recipe_version_increments(store):
    store.recipe_save("t", [{"action": "open", "url": "http://x"}], ["a"])
    second = store.recipe_save("t", [{"action": "open", "url": "http://y"}], ["b"])
    assert second.version == 2
    assert store.recipe_get("t").steps[0]["url"] == "http://y"


# --------------------------------------------------------------------------- #
# 重放
# --------------------------------------------------------------------------- #


def test_replay_success_skips_agent(store, worker):
    store.recipe_save(
        "task_recipe", [{"action": "open", "url": "http://127.0.0.1:8765/x"}], ["已加入库"]
    )
    calls = {"agent": 0}

    def fallback(task, run):
        calls["agent"] += 1
        return ExecResult(status="done", output="agent")

    result = RecipeExecutor(fallback, store=store)(make_task(), make_run())
    assert result.status == "done"
    assert calls["agent"] == 0
    assert "未使用模型" in result.output
    assert store.recipe_get("task_recipe").success_count == 1
    assert [op for op, _ in worker.calls] == ["goto", "text"]


def test_replay_miss_falls_back_to_agent(store, worker):
    worker.page_text = "什么都没有"
    store.recipe_save(
        "task_recipe", [{"action": "open", "url": "http://127.0.0.1:8765/x"}], ["已加入库"]
    )
    calls = {"agent": 0}

    def fallback(task, run):
        calls["agent"] += 1
        return ExecResult(status="done", output="agent 跑完了")

    result = RecipeExecutor(fallback, store=store)(make_task(), make_run())
    assert calls["agent"] == 1
    assert result.output.startswith("[固定步骤未命中")
    assert store.recipe_get("task_recipe").fail_count == 1


def test_replay_respects_policy_and_does_not_fall_back(store, worker):
    store.recipe_save(
        "task_recipe", [{"action": "open", "url": "http://127.0.0.1:8765/x"}], ["已加入库"]
    )
    # 步骤里塞一个花钱动作，replay 时被策略拦下
    store.recipe_save(
        "task_recipe",
        [
            {"action": "open", "url": "http://127.0.0.1:8765/x"},
            {"action": "click", "text": "立即购买"},
        ],
        ["已加入库"],
    )
    calls = {"agent": 0}

    def fallback(task, run):
        calls["agent"] += 1
        return ExecResult(status="done", output="agent")

    task = make_task(policy={"allow_domains": ["127.0.0.1"], "allow_spend": False})
    result = RecipeExecutor(fallback, store=store)(task, make_run())
    assert result.status == "needs_confirmation"
    assert calls["agent"] == 0  # 不回退去绕策略


def test_no_recipe_goes_straight_to_agent(store, worker):
    calls = {"agent": 0}

    def fallback(task, run):
        calls["agent"] += 1
        return ExecResult(status="done", output="agent")

    RecipeExecutor(fallback, store=store)(make_task(), make_run())
    assert calls["agent"] == 1
    assert worker.calls == []


# --------------------------------------------------------------------------- #
# Agent 跑通之后自动固化
# --------------------------------------------------------------------------- #


class TracingAgent:
    """模拟一次成功的浏览器操作：往运行上下文里写轨迹。"""

    def __init__(self):
        self._runtime = type("R", (), {"session_id": "sess-1"})()

    def run_task(self, prompt, session_id=None, resume=False):
        from butler.core.cron import policy as policy_mod

        ctx = policy_mod.current()
        assert ctx is not None
        for item in trace_success():
            ctx.note(
                item["action"],
                item["arguments"],
                ok=item["ok"],
                content=item["content"],
                label=item["label"],
            )
        return {"status": "completed", "report": "领到了", "stop_reason": "end_turn", "turns": 2}


def test_agent_run_records_recipe(store):
    task = make_task()
    run = make_run()
    AgentTaskExecutor(agent_factory=lambda **kw: TracingAgent())(task, run)
    recipe = store.recipe_get(task.id)
    assert recipe is not None
    assert recipe.expect == ["已加入库"]
    assert recipe.steps[-1] == {"action": "click", "text": "添加到库"}
    assert recipe.source_run == run.id


def test_blocked_run_records_no_recipe(store):
    task = make_task()

    class BlockedAgent(TracingAgent):
        def run_task(self, prompt, session_id=None, resume=False):
            from butler.core.cron import policy as policy_mod

            ctx = policy_mod.current()
            for item in trace_success():
                ctx.note(item["action"], item["arguments"], ok=True, content=item["content"])
            ctx.record_block("要花钱，停下")
            return {"status": "completed", "report": "停", "stop_reason": "end_turn", "turns": 1}

    AgentTaskExecutor(agent_factory=lambda **kw: BlockedAgent())(task, make_run())
    assert store.recipe_get(task.id) is None
