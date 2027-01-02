"""计划模式交互态：前置过滤、选项卡、单选/多选、自定义输入、回退与回滚。"""

from __future__ import annotations

import threading
import time

from butler.core.plan_mode import (
    PlanState,
    assess_trigger,
    looks_ambiguous,
    plan_mode,
)

ITEMS = [
    {
        "id": "wi_1",
        "title": "交付形态",
        "options": [
            {"id": "o_1", "label": "命令行工具"},
            {"id": "o_2", "label": "网页面板"},
        ],
        "mode": "single",
    },
    {
        "id": "wi_2",
        "title": "需要哪些能力",
        "mode": "multi",
        "detail": "可多选",
        "options": [
            {"id": "o_1", "label": "整理行程"},
            {"id": "o_2", "label": "导出发票"},
            {"id": "o_3", "label": "到点提醒"},
        ],
    },
]


def _session():
    return plan_mode.engage("s1", "做一个出差助手", items=ITEMS)


# ---------------------------------------------------------------------------
# 前置过滤
# ---------------------------------------------------------------------------


def test_chitchat_does_not_trigger_plan_mode():
    assert assess_trigger("你好").should_plan is False
    assert assess_trigger("今天天气怎么样").should_plan is False
    assert assess_trigger("谢谢，辛苦了").should_plan is False


def test_complex_task_triggers_plan_mode():
    decision = assess_trigger("帮我实现一个登录系统，然后写数据库，再部署到服务器")
    assert decision.should_plan is True
    assert "多步" in decision.reason


def test_ambiguous_request_triggers_plan_mode():
    decision = assess_trigger("这个助手用命令行还是网页来做好")
    assert decision.should_plan is True
    assert "方向" in decision.reason


def test_single_step_and_empty_input_do_not_trigger():
    assert assess_trigger("帮我翻译一下这句话").should_plan is False
    assert assess_trigger("").should_plan is False
    assert bool(assess_trigger("")) is False


def test_looks_ambiguous_needs_real_signals():
    assert looks_ambiguous("这里有两个方案，用哪个？") is True
    assert looks_ambiguous("文件已经改好了") is False


# ---------------------------------------------------------------------------
# 面板
# ---------------------------------------------------------------------------


def test_panel_has_tabs_options_and_custom_input():
    panel = _session().panel()

    assert panel is not None
    assert [tab["id"] for tab in panel["tabs"]] == ["wi_1", "wi_2"]
    assert panel["active_tab"] == "wi_1"
    assert panel["selection"] == "single"
    assert panel["selection_label"] == "单选"
    assert [option["id"] for option in panel["options"]] == ["o_1", "o_2"]
    assert all(option["checked"] is False for option in panel["options"])
    assert panel["custom_input"]["enabled"] is True
    assert panel["actions"]["start"] is False
    assert panel["actions"]["back"] is False
    assert panel["progress"] == {"decided": 0, "total": 2}


def test_single_mode_rejects_two_options():
    session = _session()
    result = session.choose("wi_1", ["o_1", "o_2"])

    assert result["success"] is False
    assert result["code"] == "single_only"
    assert session.items[0].selected == []


def test_multi_mode_accepts_two_options():
    session = _session()
    result = session.choose("wi_2", ["o_1", "o_3"])

    assert result["success"] is True
    assert session.items[1].selected == ["o_1", "o_3"]
    assert result["item"]["summary"] == "整理行程、到点提醒"
    # 答完 wi_2 后，面板回到还没决定的 wi_1
    assert result["panel"]["active_tab"] == "wi_1"
    assert result["panel"]["progress"] == {"decided": 1, "total": 2}


def test_unknown_option_is_rejected():
    session = _session()
    result = session.choose("wi_1", ["o_9"])

    assert result["code"] == "unknown_option"


def test_custom_input_alone_decides_item():
    session = _session()
    result = session.choose("wi_1", custom="最好还能同步到日历")

    assert result["success"] is True
    assert session.items[0].status == "decided"
    assert session.items[0].summary() == "补充：最好还能同步到日历"


# ---------------------------------------------------------------------------
# 开始执行 / 自动关闭
# ---------------------------------------------------------------------------


def test_start_blocked_until_every_item_decided():
    session = _session()
    session.choose("wi_1", ["o_1"])

    blocked = session.start()
    assert blocked["success"] is False
    assert blocked["code"] == "undecided"
    assert blocked["items"] == ["wi_2"]

    session.choose("wi_2", ["o_2"], custom="再支持离线")
    started = session.start()

    assert started["success"] is True
    assert session.state == PlanState.EXECUTING
    assert session.panel() is None, "开始执行后计划模式应自动关闭"
    prompt = started["prompt"]
    assert "命令行工具" in prompt
    assert "导出发票" in prompt
    assert "再支持离线" in prompt


def test_skip_unblocks_start():
    session = _session()
    session.choose("wi_1", ["o_1"])
    session.skip("wi_2")

    assert session.start()["success"] is True
    assert "跳过" in session.to_prompt()


def test_cannot_edit_after_start_without_rollback():
    session = _session()
    session.choose("wi_1", ["o_1"])
    session.choose("wi_2", ["o_1"])
    session.start()

    result = session.choose("wi_1", ["o_2"])
    assert result["success"] is False
    assert result["code"] == "not_editing"


# ---------------------------------------------------------------------------
# 回退
# ---------------------------------------------------------------------------


def test_back_restores_previous_choice():
    session = _session()
    session.choose("wi_1", ["o_1"])
    session.choose("wi_1", ["o_2"])
    assert session.items[0].selected == ["o_2"]

    result = session.back()

    assert result["success"] is True
    assert session.items[0].selected == ["o_1"], "回退应还原到上一次选择"
    assert session.items[0].status == "decided"
    assert result["panel"]["progress"] == {"decided": 1, "total": 2}


def test_back_without_history_reports_cleanly():
    result = _session().back()

    assert result["success"] is False
    assert result["code"] == "no_history"


def test_rollback_to_resets_progress_and_reopens_panel():
    session = _session()
    session.choose("wi_1", ["o_1"])
    session.choose("wi_2", ["o_1"])
    session.start()
    session.finish("wi_1", ok=True)

    result = session.rollback_to("wi_2")

    assert result["success"] is True
    assert result["reset"] == ["wi_2"]
    assert session.state == PlanState.DRAFT
    assert session.panel() is not None, "回滚后应重新打开面板"
    assert session.items[1].status == "pending"
    assert session.items[1].selected == ["o_1"], "已选过的选项保留，少点一次"
    assert session.start()["code"] == "undecided", "回滚后必须重新确认才能继续"


def test_finish_all_items_closes_session():
    session = _session()
    session.choose("wi_1", ["o_1"])
    session.choose("wi_2", ["o_2"])
    session.start()
    session.finish("wi_1", ok=True)
    session.finish("wi_2", ok=False, note="发票接口没有权限")

    assert session.state == PlanState.DONE
    assert session.items[1].note == "发票接口没有权限"


# ---------------------------------------------------------------------------
# 执行途中再次弹面板
# ---------------------------------------------------------------------------


def test_interrupt_reopens_panel_and_resumes_after_choice():
    session = _session()
    session.choose("wi_1", ["o_1"])
    session.choose("wi_2", ["o_1"])
    session.start()

    popped = session.interrupt(
        "导出用哪个格式",
        options=[{"id": "m_1", "label": "CSV"}, {"id": "m_2", "label": "Excel"}],
    )

    assert popped["success"] is True
    assert session.state == PlanState.INTERRUPTED
    panel = popped["panel"]
    assert panel["question"] == "导出用哪个格式"
    assert panel["custom_input"]["enabled"] is True, "临时决策点同样要能自定义输入"

    answered = session.choose("q_1", ["m_2"])

    assert answered["success"] is True
    assert session.state == PlanState.EXECUTING
    assert session.panel() is None, "答完继续跑，面板重新收起"
    assert "导出用哪个格式 → Excel" in session.to_prompt()


def test_interrupt_only_during_execution():
    session = _session()
    result = session.interrupt("要不要加缓存")

    assert result["success"] is False
    assert result["code"] == "not_executing"


def test_manager_collects_open_panels():
    session = _session()
    session.choose("wi_1", ["o_1"])
    assert len(plan_mode.open_panels()) >= 1

    session.choose("wi_2", ["o_1"])
    session.start()
    assert all(panel["session_id"] != "s1" for panel in plan_mode.open_panels())

    assert plan_mode.drop("s1") is True


# ---------------------------------------------------------------------------
# 阻塞等待（对话线程靠它停下来等人）
# ---------------------------------------------------------------------------


def test_wait_started_returns_after_start():
    session = _session()
    session.choose("wi_1", ["o_1"])
    session.choose("wi_2", ["o_1"])

    threading.Thread(
        target=lambda: (time.sleep(0.05), session.start()), daemon=True
    ).start()

    assert session.wait_started(2.0) == "started"


def test_wait_started_times_out():
    assert _session().wait_started(1.0) == "timeout"


def test_cancel_closes_panel_and_wakes_waiter():
    session = _session()
    threading.Thread(
        target=lambda: (time.sleep(0.05), session.cancel("不做了")), daemon=True
    ).start()

    assert session.wait_started(2.0) == "cancelled"
    assert session.panel() is None, "取消后面板应收起"
    assert session.start()["code"] == "cancelled"


def test_wait_pending_returns_answer():
    session = _session()
    session.choose("wi_1", ["o_1"])
    session.choose("wi_2", ["o_1"])
    session.start()
    session.interrupt("导出用哪个格式", options=[{"id": "m_1", "label": "CSV"}])

    threading.Thread(
        target=lambda: (time.sleep(0.05), session.choose("q_1", ["m_1"])), daemon=True
    ).start()

    assert session.wait_pending(2.0) == "CSV"
    assert session.state == PlanState.EXECUTING


def test_wait_pending_timeout_cancels_panel():
    session = _session()
    session.choose("wi_1", ["o_1"])
    session.choose("wi_2", ["o_1"])
    session.start()
    session.interrupt("导出用哪个格式", options=[{"id": "m_1", "label": "CSV"}])

    assert session.wait_pending(1.0) is None
    assert session.state == PlanState.CANCELLED
    assert session.panel() is None


def test_focus_switches_active_tab():
    session = _session()
    assert session.panel()["active_tab"] == "wi_1"

    session.focus("wi_2")
    assert session.panel()["active_tab"] == "wi_2"
    assert session.focus("nope")["code"] == "not_found"
