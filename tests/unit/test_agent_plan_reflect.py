# -*- coding: utf-8 -*-
"""规划器 / 反思器 与 AgentRuntime 集成测试（Plan-Execute-Reflect）。"""

from __future__ import annotations

from butler.core.agent_runtime.agent_runtime import AgentConfig, AgentRuntime
from butler.core.agent_runtime.context_manager import ContextManager
from butler.core.agent_runtime.event_stream import EventStream
from butler.core.agent_runtime.permission import PermissionSystem
from butler.core.agent_runtime.planner import Planner, Reflector, needs_planning
from butler.core.agent_runtime.tool_registry import ToolRegistry


# ---------------------------------------------------------------------------
# 构造辅助
# ---------------------------------------------------------------------------

def _tool_call(tid: str = "t1", name: str = "echo", args: str = "{}") -> dict:
    return {"id": tid, "type": "function", "function": {"name": name, "arguments": args}}


def _make_runtime(main_llm, planner=None, reflector=None):
    config = AgentConfig(llm_call_handler=main_llm, system_prompt="", max_turns=10)
    tools = ToolRegistry()
    tools.register(
        handler=lambda arguments, **ctx: {"success": True, "content": "done"},
        name="echo",
        description="echo tool",
        parameters={"type": "object", "properties": {}, "required": []},
    )
    return AgentRuntime(
        config,
        tools,
        PermissionSystem(),
        ContextManager(),
        EventStream(),
        planner=planner,
        reflector=reflector,
    )


# ---------------------------------------------------------------------------
# needs_planning
# ---------------------------------------------------------------------------

def test_needs_planning_simple_greeting_is_false():
    assert needs_planning("你好") is False
    assert needs_planning("谢谢") is False


def test_needs_planning_complex_task_is_true():
    assert needs_planning("帮我实现一个登录系统，然后写数据库，再部署到服务器") is True


# ---------------------------------------------------------------------------
# 规划 + 反思闭环
# ---------------------------------------------------------------------------

def test_plan_injected_and_reflection_done():
    """复杂任务：先规划（注入计划），执行一轮工具后反思判定 done，LLM 给出最终回复。"""
    calls = {"main": 0}

    def main_llm(messages, tools, **kw):
        calls["main"] += 1
        if calls["main"] == 1:
            # 第一轮：调用工具
            return {"content": "", "tool_calls": [_tool_call()], "stop_reason": "tool_use"}
        # 反思判定 done 后：给出最终回复（无工具调用）
        return {"content": "任务完成", "tool_calls": [], "stop_reason": "end_turn"}

    planner = Planner(
        lambda messages, tools, **kw: {
            "content": '{"steps": ["步骤1", "步骤2"]}',
            "tool_calls": [],
            "stop_reason": "end_turn",
        }
    )
    reflector = Reflector(
        lambda messages, tools, **kw: {
            "content": '{"verdict": "done", "critique": "已完成", "next_step": ""}',
            "tool_calls": [],
            "stop_reason": "end_turn",
        }
    )

    runtime = _make_runtime(main_llm, planner=planner, reflector=reflector)
    result = runtime.run("帮我实现一个登录系统，然后写数据库")

    msgs = runtime.state.messages
    kinds = [m.metadata.get("kind") for m in msgs]

    assert "plan" in kinds, "应注入计划"
    assert "reflection_done" in kinds, "反思判定 done 后应注入收尾提示"
    assert result["response"] == "任务完成", "最终回复应由 LLM 生成"


def test_reflection_revise_injects_guidance():
    """反思判定 revise：注入修正建议，循环继续。"""
    calls = {"main": 0}

    def main_llm(messages, tools, **kw):
        calls["main"] += 1
        if calls["main"] == 1:
            return {"content": "", "tool_calls": [_tool_call()], "stop_reason": "tool_use"}
        return {"content": "已按新方向完成", "tool_calls": [], "stop_reason": "end_turn"}

    reflector = Reflector(
        lambda messages, tools, **kw: {
            "content": '{"verdict": "revise", "critique": "方向有误", "next_step": "换一种做法"}',
            "tool_calls": [],
            "stop_reason": "end_turn",
        }
    )

    runtime = _make_runtime(main_llm, reflector=reflector)
    result = runtime.run("帮我实现一个登录系统")

    kinds = [m.metadata.get("kind") for m in runtime.state.messages]
    assert "reflection" in kinds, "revise 应注入反思指导"
    assert result["response"] == "已按新方向完成"


# ---------------------------------------------------------------------------
# 向后兼容
# ---------------------------------------------------------------------------

def test_no_planner_reflector_is_pure_react():
    """不传 planner/reflector：行为不变，无计划/反思消息注入。"""
    calls = {"main": 0}

    def main_llm(messages, tools, **kw):
        calls["main"] += 1
        if calls["main"] == 1:
            return {"content": "", "tool_calls": [_tool_call()], "stop_reason": "tool_use"}
        return {"content": "完成", "tool_calls": [], "stop_reason": "end_turn"}

    runtime = _make_runtime(main_llm)
    result = runtime.run("帮我实现一个登录系统，然后写数据库")

    kinds = [m.metadata.get("kind") for m in runtime.state.messages]
    assert "plan" not in kinds
    assert "reflection" not in kinds
    assert "reflection_done" not in kinds
    assert result["response"] == "完成"
