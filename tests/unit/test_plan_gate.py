"""计划模式接线：拆解、开工前拦截、执行途中求助、面板动作接口。"""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

from butler.core import plan_gate
from butler.core.agent_runtime.tool_registry import ToolRegistry
from butler.core.plan_mode import PlanState

ITEMS_JSON = (
    '{"items": ['
    '{"title": "交付形态", "mode": "single", "options": [{"label": "命令行"}, {"label": "网页"}]},'
    '{"title": "要哪些能力", "mode": "multi", '
    '"options": [{"label": "整理行程"}, {"label": "导出发票"}]}'
    "]}"
)


class FakeJob:
    """``open_for_job`` 只要求 id / text / add_step / status 这几样。"""

    def __init__(self, text: str, job_id: str = "job_1"):
        self.id = job_id
        self.text = text
        self.status = "running"
        self.steps: list[tuple[str, str, str]] = []

    def add_step(self, kind: str, title: str, detail: str = "") -> None:
        self.steps.append((kind, title, detail))


def _llm(content: str):
    return lambda messages, tools, **kwargs: {"content": content, "tool_calls": []}


def _wait_until(predicate, timeout: float = 2.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


# ---------------------------------------------------------------------------
# 拆解
# ---------------------------------------------------------------------------


def test_decompose_parses_items():
    items = plan_gate.decompose("做个出差助手", _llm(ITEMS_JSON))

    assert items is not None
    assert [item["title"] for item in items] == ["交付形态", "要哪些能力"]
    assert items[1]["mode"] == "multi"
    assert [option["label"] for option in items[1]["options"]] == ["整理行程", "导出发票"]


def test_decompose_drops_items_without_options_and_bad_json():
    assert plan_gate.decompose("x", _llm('{"items": [{"title": "空项"}]}')) is None
    assert plan_gate.decompose("x", _llm("我不是 JSON")) is None
    assert plan_gate.decompose("x", None) is None


# ---------------------------------------------------------------------------
# 开工前拦截
# ---------------------------------------------------------------------------


def test_chitchat_skips_plan_mode_entirely():
    job = FakeJob("你好")
    outcome = plan_gate.open_for_job(job, _llm(ITEMS_JSON))

    assert outcome["triggered"] is False
    assert plan_gate.panel_for(job.id) is None
    assert job.status == "running"


def test_gate_releases_after_user_starts():
    job = FakeJob("帮我做个出差助手，命令行还是网页都行")

    def answer() -> None:
        assert _wait_until(lambda: plan_gate.panel_for(job.id) is not None)
        panel = plan_gate.panel_for(job.id)
        plan_gate.choose(job.id, panel["active_tab"], [panel["options"][0]["id"]])
        panel = plan_gate.panel_for(job.id)
        plan_gate.choose(job.id, panel["active_tab"], [panel["options"][1]["id"]])
        plan_gate.start(job.id)

    threading.Thread(target=answer, daemon=True).start()
    outcome = plan_gate.open_for_job(job, _llm(ITEMS_JSON), timeout_s=5.0)

    assert outcome["started"] is True
    assert "命令行" in outcome["prompt"]
    assert "导出发票" in outcome["prompt"]
    assert plan_gate.panel_for(job.id) is None, "点完开始，面板应收起"
    assert job.status == "running"


def test_gate_timeout_falls_back_to_direct_run():
    job = FakeJob("帮我做个出差助手，命令行还是网页都行")

    outcome = plan_gate.open_for_job(job, _llm(ITEMS_JSON), timeout_s=1.0)

    assert outcome["triggered"] is True
    assert outcome["started"] is False
    assert outcome["prompt"] is None
    assert job.status == "running", "超时后要恢复成正常执行状态"
    assert plan_gate.panel_for(job.id) is None
    assert any("没等到你选" in step[1] for step in job.steps)


# ---------------------------------------------------------------------------
# 执行途中求助
# ---------------------------------------------------------------------------


def test_ask_direction_tool_blocks_and_returns_choice():
    registry = ToolRegistry()
    runtime = SimpleNamespace(tools=registry)
    assert plan_gate.install_direction_tool(runtime, "job_2", timeout_s=5.0) is True
    assert "ask_direction" in registry.list_names()

    results: list[dict] = []

    def call() -> None:
        results.append(
            registry.get("ask_direction").execute(
                {"question": "导出用什么格式", "options": [{"label": "CSV"}, {"label": "Excel"}]}
            ).content
        )

    worker = threading.Thread(target=call, daemon=True)
    worker.start()

    assert _wait_until(lambda: plan_gate.panel_for("job_2") is not None)
    panel = plan_gate.panel_for("job_2")
    assert panel["selection"] == "single"
    plan_gate.choose("job_2", panel["active_tab"], [panel["options"][0]["id"]])

    worker.join(timeout=3.0)
    assert results and "CSV" in results[0]


def test_ask_direction_timeout_returns_judgement_hint():
    registry = ToolRegistry()
    runtime = SimpleNamespace(tools=registry)
    plan_gate.install_direction_tool(runtime, "job_3", timeout_s=1.0)

    content = (
        registry.get("ask_direction")
        .execute({"question": "选哪个", "options": [{"label": "A"}]})
        .content
    )

    assert "最佳判断" in content


# ---------------------------------------------------------------------------
# 面板动作
# ---------------------------------------------------------------------------


def test_panel_actions_require_session():
    assert plan_gate.choose("nope", "wi_1", ["o_1"])["code"] == "no_session"
    assert plan_gate.start("nope")["code"] == "no_session"


def test_panel_actions_roundtrip():
    session = plan_gate.attach(
        "job_4",
        "做个助手",
        [
            {
                "id": "wi_1",
                "title": "交付形态",
                "mode": "single",
                "options": [{"id": "o_1", "label": "命令行"}, {"id": "o_2", "label": "网页"}],
            },
        ],
    )
    assert session.state == PlanState.DRAFT

    chosen = plan_gate.choose("job_4", "wi_1", ["o_2"])
    assert chosen["panel"]["options"][1]["checked"] is True

    focused = plan_gate.focus("job_4", "wi_1")
    assert focused["panel"]["active_tab"] == "wi_1"

    started = plan_gate.start("job_4")
    assert started["success"] is True
    assert started["panel"] is None
    assert "网页" in started["prompt"]

    rolled = plan_gate.rollback("job_4", "wi_1")
    assert rolled["success"] is True
    assert rolled["panel"]["active_tab"] == "wi_1"

    cancelled = plan_gate.cancel("job_4", "不做了")
    assert cancelled["success"] is True
    assert plan_gate.panel_for("job_4") is None


def test_back_undoes_last_choice():
    plan_gate.attach(
        "job_5",
        "做个助手",
        [
            {
                "id": "wi_1",
                "title": "交付形态",
                "options": [{"id": "o_1", "label": "命令行"}, {"id": "o_2", "label": "网页"}],
            }
        ],
    )
    plan_gate.choose("job_5", "wi_1", ["o_1"])
    plan_gate.choose("job_5", "wi_1", ["o_2"])

    undone = plan_gate.back("job_5")

    assert undone["success"] is True
    assert undone["panel"]["options"][0]["checked"] is True


# ---------------------------------------------------------------------------
# 页面接口
# ---------------------------------------------------------------------------


def test_ui_api_plan_actions():
    from butler.core import ui_api

    plan_gate.attach(
        "job_6",
        "做个助手",
        [{"id": "wi_1", "title": "交付形态", "options": [{"id": "o_1", "label": "命令行"}]}],
    )

    chosen = ui_api.handle_ui_feature(
        "plan/choose", {"job_id": "job_6", "item_id": "wi_1", "options": ["o_1"]}
    )
    assert chosen["success"] is True
    assert chosen["plan"]["options"][0]["checked"] is True

    started = ui_api.handle_ui_feature("plan/start", {"job_id": "job_6"})
    assert started["success"] is True
    assert started["plan"] is None

    assert ui_api.handle_ui_feature("plan/start", {})["code"] == "bad_request"
    assert ui_api.handle_ui_feature("plan/start", {"job_id": "nope"})["code"] == "no_session"


# ---------------------------------------------------------------------------
# 回滚入口 & 执行途中自动判定
# ---------------------------------------------------------------------------


def test_overview_allows_rollback_only_while_running():
    from butler.core.plan_mode import PlanState

    session = plan_gate.attach(
        "job_7",
        "做个助手",
        [{"id": "wi_1", "title": "交付形态", "options": [{"id": "o_1", "label": "命令行"}]}],
    )
    assert plan_gate.overview_for("job_7")["can_rollback"] is False, "还在选，不用回滚"

    plan_gate.choose("job_7", "wi_1", ["o_1"])
    plan_gate.start("job_7")
    overview = plan_gate.overview_for("job_7")
    assert overview["state"] == PlanState.EXECUTING.value
    assert overview["can_rollback"] is True
    assert overview["items"][0]["title"] == "交付形态"

    assert plan_gate.rollback("job_7", "wi_1")["success"] is True
    assert plan_gate.panel_for("job_7") is not None, "回滚后面板重新打开"
    assert plan_gate.overview_for("job_7")["can_rollback"] is False
    assert session.state == PlanState.DRAFT


def test_no_overview_without_session():
    assert plan_gate.overview_for("nope") is None


def test_guard_ambiguity_nudges_next_round():
    replies = [
        {"content": "这里有两个方案，你选哪个？", "tool_calls": []},
        {"content": "好，那我按方案一往下做。", "tool_calls": []},
    ]
    seen: list[list[dict]] = []

    def handler(messages, **_kwargs):
        seen.append(list(messages))
        return replies[len(seen) - 1]

    runtime = SimpleNamespace(config=SimpleNamespace(llm_call_handler=handler))
    assert plan_gate.guard_ambiguity(runtime) is True
    assert plan_gate.guard_ambiguity(runtime) is False, "不许重复包装"

    runtime.config.llm_call_handler(messages=[{"role": "user", "content": "做个助手"}])
    runtime.config.llm_call_handler(messages=[{"role": "user", "content": "做个助手"}])

    assert all("ask_direction" not in str(message) for message in seen[0])
    assert any("ask_direction" in str(message) for message in seen[1]), "上一轮含糊，这一轮要提醒"


def test_guard_ambiguity_skips_tool_calls():
    replies = [{"content": "两个方向都行，你选哪个？", "tool_calls": [{"id": "1"}]}, {"content": "继续"}]
    seen: list[list[dict]] = []

    def handler(messages, **_kwargs):
        seen.append(list(messages))
        return replies[len(seen) - 1]

    runtime = SimpleNamespace(config=SimpleNamespace(llm_call_handler=handler))
    plan_gate.guard_ambiguity(runtime)
    runtime.config.llm_call_handler(messages=[])
    runtime.config.llm_call_handler(messages=[])

    assert all("ask_direction" not in str(message) for message in seen[1]), "已经在调工具，不用催"
