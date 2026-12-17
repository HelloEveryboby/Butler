"""子代理系统（Claude Code 同款）回归测试。

覆盖：
    - frontmatter 解析与文件名兜底
    - 多目录发现顺序（内置 → 用户级 → 项目级 → Claude Code 目录）
    - 工具白名单 / 拒绝列表 / 默认不给 task（禁止嵌套）
    - 委托时的隔离上下文、模型透传、深度上限
    - 并行派发的顺序与失败隔离
    - task 工具的并行分支
"""

from __future__ import annotations

import types
from pathlib import Path

import pytest

from butler.core.agent_runtime import agent_runtime as runtime_module
from butler.core.agent_runtime.event_stream import EventStream
from butler.core.agent_runtime.permission import PermissionMode, PermissionSystem
from butler.core.agent_runtime.subagent_manager import (
    SubagentDefinition,
    SubagentManager,
)
from butler.core.agent_runtime.subagent_tools import register_subagent_tools
from butler.core.agent_runtime.tool_registry import ToolRegistry

# ---------- 解析 ----------


def test_parse_frontmatter_all_fields():
    content = """---
name: auditor
description: 安全审计
tools: [read, grep]
disallowed_tools: [bash]
model: gpt-4o-mini
max_turns: 7
permission_mode: plan
allow_nesting: true
---
你是审计员。
"""
    definition = SubagentDefinition.from_markdown(content)
    assert definition.name == "auditor"
    assert definition.description == "安全审计"
    assert definition.tools == ["read", "grep"]
    assert definition.disallowed_tools == ["bash"]
    assert definition.model == "gpt-4o-mini"
    assert definition.max_turns == 7
    assert definition.permission_mode == "plan"
    assert definition.allow_nesting is True
    assert definition.system_prompt == "你是审计员。"


def test_parse_defaults_when_frontmatter_sparse():
    definition = SubagentDefinition.from_markdown("---\nname: x\ndescription: y\n---\n提示")
    assert definition.model == "inherit"
    assert definition.max_turns == 30
    assert definition.allow_nesting is False
    assert definition.tools == []


def test_from_file_falls_back_to_filename(tmp_path: Path):
    path = tmp_path / "nameless.md"
    path.write_text("没有 frontmatter 的定义", encoding="utf-8")
    definition = SubagentDefinition.from_file(path)
    assert definition.name == "nameless"
    assert definition.description == "没有 frontmatter 的定义"
    assert definition.system_prompt == ""
    assert definition.source == str(path)


def test_serialize_roundtrip_keeps_nesting_flag():
    definition = SubagentDefinition(
        name="a", description="d", system_prompt="p", allow_nesting=True, model="m"
    )
    again = SubagentDefinition.from_markdown(definition.to_markdown())
    assert again.name == "a"
    assert again.allow_nesting is True
    assert again.model == "m"


# ---------- 发现 ----------


def _write_agent(directory: Path, name: str, desc: str, extra: str = "") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.md"
    path.write_text(
        f"---\nname: {name}\ndescription: {desc}\n{extra}---\n你是 {name}。",
        encoding="utf-8",
    )
    return path


def test_load_all_prefers_later_directories(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    project = tmp_path / "proj"
    _write_agent(home / ".butler" / "agents", "same", "用户级")
    _write_agent(project / ".butler" / "agents", "same", "项目级 butler")
    _write_agent(project / ".claude" / "agents", "only-cc", "只有 Claude 目录有")

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    manager = SubagentManager()
    summary = manager.load_all(project)

    assert manager.get_agent("same").description == "项目级 butler"
    assert manager.get_agent("only-cc").description == "只有 Claude 目录有"
    # 内置三个子代理始终在
    assert {"explorer", "reviewer", "worker"} <= {a.name for a in manager.list_agents()}
    assert summary


def test_load_all_claude_dir_wins_over_butler_dir(tmp_path: Path, monkeypatch):
    """同名时后加载的 .claude/agents 覆盖 .butler/agents（兼容优先）。"""
    home = tmp_path / "home"
    project = tmp_path / "proj"
    _write_agent(project / ".butler" / "agents", "dup", "butler 版")
    _write_agent(project / ".claude" / "agents", "dup", "claude 版")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))

    manager = SubagentManager()
    manager.load_all(project)
    assert manager.get_agent("dup").description == "claude 版"


def test_broken_file_does_not_break_loading(tmp_path: Path):
    directory = tmp_path / "agents"
    _write_agent(directory, "good", "正常")
    (directory / "bad.md").write_text("---\nname: [oops\ndescription: x\n---\n", encoding="utf-8")
    manager = SubagentManager()
    assert manager.load_from_directory(directory) == 1
    assert manager.get_agent("good") is not None


def test_missing_description_gets_placeholder(tmp_path: Path):
    directory = tmp_path / "agents"
    directory.mkdir()
    (directory / "nodesc.md").write_text("---\nname: nodesc\n---\n提示", encoding="utf-8")
    manager = SubagentManager()
    manager.load_from_directory(directory)
    assert "未填写 description" in manager.get_agent("nodesc").description


# ---------- 工具隔离 ----------


def _registry_with(*names: str) -> ToolRegistry:
    registry = ToolRegistry()
    for name in names:
        registry.register(
            handler=lambda arguments, **kw: {"success": True, "content": "ok"},
            name=name,
            description=f"{name} tool",
            parameters={"type": "object", "properties": {}},
        )
    return registry


def test_tool_whitelist_and_task_removed():
    parent = _registry_with("read", "write", "task", "list_subagents")
    manager = SubagentManager()
    definition = SubagentDefinition(name="r", description="d", tools=["read", "write", "task"])
    child = manager._create_isolated_tools(parent, definition)
    assert child.list_names() == ["read", "write"]  # 白名单生效，task 被摘掉


def test_disallowed_tools_win_over_allow_list():
    parent = _registry_with("read", "bash")
    manager = SubagentManager()
    definition = SubagentDefinition(
        name="r", description="d", tools=["read", "bash"], disallowed_tools=["bash"]
    )
    child = manager._create_isolated_tools(parent, definition)
    assert child.list_names() == ["read"]


def test_empty_allow_list_inherits_everything_except_nesting_tools():
    parent = _registry_with("read", "write", "task", "list_subagents")
    manager = SubagentManager()
    child = manager._create_isolated_tools(parent, SubagentDefinition(name="r", description="d"))
    assert child.list_names() == ["read", "write"]


# ---------- 委托 ----------


class _FakeChildRuntime:
    """替代 AgentRuntime，记录构造参数并返回固定结果。"""

    instances: list[_FakeChildRuntime] = []

    def __init__(self, config, tool_registry, permission_system, context_manager, event_stream):
        self.config = config
        self.tools = tool_registry
        self.permissions = permission_system
        self.context = context_manager
        self.events = event_stream
        self.prompt = ""
        _FakeChildRuntime.instances.append(self)

    def run(self, prompt, **kwargs):
        self.prompt = prompt
        return {"response": f"done:{prompt}", "stop_reason": "end_turn", "turns": 2, "events": []}


def _fake_parent() -> types.SimpleNamespace:
    return types.SimpleNamespace(
        tools=_registry_with("read", "write", "task"),
        events=EventStream(),
        config=types.SimpleNamespace(
            context_token_limit=1000,
            compaction_threshold=0.8,
            llm_call_handler=lambda **kw: {},
            auto_confirm_handler=None,
            enable_self_healing=False,
        ),
        permissions=PermissionSystem(),
        context=types.SimpleNamespace(),
    )


@pytest.fixture(autouse=True)
def _patch_runtime(monkeypatch):
    _FakeChildRuntime.instances = []
    monkeypatch.setattr(runtime_module, "AgentRuntime", _FakeChildRuntime)
    yield


def test_delegate_isolates_context_and_passes_model():
    parent = _fake_parent()
    parent.permissions.set_mode(PermissionMode.BYPASS_PERMISSIONS)
    manager = SubagentManager()
    manager.register(
        SubagentDefinition(
            name="cheap",
            description="用便宜模型跑",
            system_prompt="你是 cheap",
            tools=["read"],
            model="gpt-4o-mini",
            max_turns=3,
        )
    )

    result = manager.delegate("cheap", "看下目录", parent_runtime=parent)

    assert result["response"] == "done:看下目录"
    assert result["agent"] == "cheap"
    child = _FakeChildRuntime.instances[-1]
    assert child.config.model == "gpt-4o-mini"
    assert child.config.max_turns == 3
    assert child.config.system_prompt == "你是 cheap"
    assert child.tools.list_names() == ["read"]
    # 父代理是 BYPASS，子代理必须回落 DEFAULT
    assert child.permissions.mode == PermissionMode.DEFAULT
    # 子 runtime 有独立上下文与事件流
    assert child.context is not parent.context
    assert child.events is not parent.events


def test_delegate_inherit_model_stays_empty():
    parent = _fake_parent()
    manager = SubagentManager()
    manager.register(SubagentDefinition(name="a", description="d", model="inherit"))
    manager.delegate("a", "任务", parent_runtime=parent)
    assert _FakeChildRuntime.instances[-1].config.model == ""


def test_delegate_depth_limit(monkeypatch):
    parent = _fake_parent()
    manager = SubagentManager(max_depth=1)
    manager.register(SubagentDefinition(name="a", description="d"))

    manager._local.depth = 1
    with pytest.raises(RuntimeError, match="nesting depth"):
        manager.delegate("a", "任务", parent_runtime=parent)


def test_delegate_unknown_agent_lists_available():
    manager = SubagentManager()
    manager.register(SubagentDefinition(name="a", description="d"))
    with pytest.raises(KeyError, match="可用: a"):
        manager.delegate("nope", "任务", parent_runtime=_fake_parent())


def test_delegate_swallows_child_crash():
    parent = _fake_parent()
    manager = SubagentManager()
    manager.register(SubagentDefinition(name="a", description="d"))

    class _Boom(_FakeChildRuntime):
        def run(self, prompt, **kwargs):
            raise RuntimeError("boom")

    runtime_module.AgentRuntime = _Boom  # type: ignore[assignment]
    result = manager.delegate("a", "任务", parent_runtime=parent)
    assert result["stop_reason"] == "error"
    assert "boom" in result["response"]


def test_delegate_emits_spawn_and_return_events():
    parent = _fake_parent()
    manager = SubagentManager()
    manager.register(SubagentDefinition(name="a", description="d"))
    manager.delegate("a", "任务", parent_runtime=parent)
    types_seen = [e.type.value for e in parent.events.events]
    assert "subagent_spawn" in types_seen
    assert "subagent_return" in types_seen


def test_delegate_many_keeps_order_and_isolates_failures():
    parent = _fake_parent()
    manager = SubagentManager()
    manager.register(SubagentDefinition(name="ok", description="d"))

    def fake_delegate(name, prompt, parent_runtime=None, **kwargs):
        if name == "bad":
            raise RuntimeError("nope")
        return {"agent": name, "response": f"{name}:{prompt}", "stop_reason": "end_turn"}

    manager.delegate = fake_delegate  # type: ignore[method-assign]
    results = manager.delegate_many([("ok", "1"), ("bad", "2"), ("ok", "3")], parent)

    assert [r["response"] for r in results[:1]] == ["ok:1"]
    assert results[1]["stop_reason"] == "error"
    assert results[2]["response"] == "ok:3"


# ---------- task 工具 ----------


def test_task_tool_runs_single_agent():
    registry = ToolRegistry()
    manager = SubagentManager()
    manager.register(SubagentDefinition(name="worker", description="d"))

    calls = []

    def delegate(name, prompt, parent_runtime=None, **kwargs):
        calls.append((name, prompt))
        return {"agent": name, "response": "ok", "stop_reason": "end_turn", "turns": 1}

    manager.delegate = delegate  # type: ignore[method-assign]
    runtime = types.SimpleNamespace()

    register_subagent_tools(registry, runtime, manager)
    result = registry.execute("task", {"prompt": "干活", "agent": "worker"})

    assert result.success is True
    assert calls == [("worker", "干活")]
    assert "subagent:worker" in result.content


def test_task_tool_parallel_branch():
    registry = ToolRegistry()
    manager = SubagentManager()
    manager.register(SubagentDefinition(name="a", description="d"))
    manager.register(SubagentDefinition(name="b", description="d"))

    seen = {}

    def delegate_many(tasks, parent_runtime=None, **kwargs):
        seen["tasks"] = tasks
        return [
            {"agent": name, "response": "ok", "stop_reason": "end_turn", "turns": 1}
            for name, _ in tasks
        ]

    manager.delegate_many = delegate_many  # type: ignore[method-assign]
    register_subagent_tools(registry, types.SimpleNamespace(), manager)

    result = registry.execute(
        "task",
        {"tasks": [{"agent": "a", "prompt": "一"}, {"agent": "b", "prompt": "二"}]},
    )

    assert result.success is True
    assert seen["tasks"] == [("a", "一"), ("b", "二")]
    assert "subagent:a" in result.content
    assert "subagent:b" in result.content


def test_task_tool_rejects_empty_prompt():
    registry = ToolRegistry()
    manager = SubagentManager()
    manager.register(SubagentDefinition(name="a", description="d"))
    register_subagent_tools(registry, types.SimpleNamespace(), manager)

    result = registry.execute("task", {"prompt": "   "})
    assert result.success is False
    assert "prompt" in result.error


def test_task_tool_unknown_agent():
    registry = ToolRegistry()
    manager = SubagentManager()
    manager.register(SubagentDefinition(name="a", description="d"))
    register_subagent_tools(registry, types.SimpleNamespace(), manager)

    result = registry.execute("task", {"prompt": "干活", "agent": "ghost"})
    assert result.success is False
    assert "未知子代理" in result.error


def test_task_tool_description_lists_agents():
    registry = ToolRegistry()
    manager = SubagentManager()
    manager.register(SubagentDefinition(name="reviewer", description="代码审查"))
    register_subagent_tools(registry, types.SimpleNamespace(), manager)

    executor = registry.get("task")
    assert "reviewer" in executor.definition.description
    assert executor.definition.is_concurrency_safe is True


def test_search_dirs_uses_invoke_cwd(monkeypatch, tmp_path):
    """启动器透传的 BUTLER_INVOKE_CWD 决定项目级目录。"""
    monkeypatch.setenv("BUTLER_INVOKE_CWD", str(tmp_path))
    dirs = SubagentManager.search_dirs()
    assert tmp_path / ".butler" / "agents" in dirs
    assert tmp_path / ".claude" / "agents" in dirs


def test_tool_list_comma_string_and_inherit_keyword():
    """tools 支持逗号串；写 inherit/all 视为继承全部。"""
    from butler.core.agent_runtime.subagent_manager import SubagentDefinition

    def _defn(tools_line: str):
        return SubagentDefinition.from_markdown(
            "---\nname: a\ndescription: d\ntools: " + tools_line + "\n---\nbody"
        )

    assert _defn("read, grep,ls").tools == ["read", "grep", "ls"]
    assert _defn("inherit").tools == []
    assert _defn("all").tools == []


def test_allow_nesting_reattaches_task_tool():
    """allow_nesting=True 才给子 runtime 挂回 task；默认一个都不挂。"""
    for name, nesting, expect in (("plain", False, False), ("nester", True, True)):
        manager = SubagentManager()
        manager.register(
            SubagentDefinition(
                name=name,
                description="d",
                system_prompt="p",
                tools=["inherit"],
                allow_nesting=nesting,
            )
        )
        manager.delegate(name, "任务", parent_runtime=_fake_parent())
        names = _FakeChildRuntime.instances[-1].tools.list_names()
        assert ("task" in names) is expect, (name, names)


# ---------- Agent Teams ----------


def _team_manager():
    manager = SubagentManager()
    manager.register(
        SubagentDefinition(
            name="api-reviewer",
            description="审接口",
            system_prompt="p",
            team="backend",
            display_name="接口审查员",
            tools=["read"],
        )
    )
    manager.register(
        SubagentDefinition(
            name="db-reviewer",
            description="审库表",
            system_prompt="p",
            team="backend",
            display_name="库表审查员",
            tools=["read"],
        )
    )
    manager.register(
        SubagentDefinition(
            name="ui-helper", description="改样式", system_prompt="p", team="frontend"
        )
    )
    return manager


def test_team_grouping_and_display_name():
    manager = _team_manager()
    teams = manager.list_teams()
    assert list(teams) == ["backend", "frontend"]
    assert [m.name for m in teams["backend"]] == ["api-reviewer", "db-reviewer"]
    assert teams["backend"][0].display_name == "接口审查员"
    # 没写 team 的归入 default
    manager.register(SubagentDefinition(name="solo", description="d", system_prompt="p"))
    assert manager.get_team("default")[0].name == "solo"


def test_describe_for_prompt_groups_by_team():
    text = _team_manager().describe_for_prompt()
    assert "[团队 backend]" in text and "[团队 frontend]" in text
    assert "接口审查员" in text
    assert text.index("[团队 backend]") < text.index("[团队 frontend]")


def test_resolve_ref_forms():
    manager = _team_manager()
    assert manager.resolve("api-reviewer")[1].name == "api-reviewer"
    assert manager.resolve("接口审查员")[1].name == "api-reviewer"  # 展示名
    assert manager.resolve("backend/api-reviewer")[1].name == "api-reviewer"
    assert manager.resolve("backend:api-reviewer")[1].name == "api-reviewer"
    team, definition = manager.resolve("@backend")
    assert (team, definition) == ("backend", None)
    assert manager.resolve("nope") == (None, None)


def test_delegate_team_runs_members_in_parallel():
    manager = _team_manager()
    result = manager.delegate_team("backend", "审一下", parent_runtime=_fake_parent())
    assert result["team"] == "backend"
    assert result["members"] == ["api-reviewer", "db-reviewer"]
    assert result["stop_reason"] == "end_turn"
    assert "接口审查员" in result["response"] and "库表审查员" in result["response"]
    assert len(_FakeChildRuntime.instances) >= 2


def test_delegate_team_unknown_team_raises():
    with pytest.raises(KeyError, match="不存在"):
        _team_manager().delegate_team("ghost", "x", parent_runtime=_fake_parent())


def test_delegate_rejects_team_ref_says_use_delegate_team():
    with pytest.raises(ValueError, match="delegate_team"):
        _team_manager().delegate("backend", "x", parent_runtime=_fake_parent())


def test_task_tool_dispatches_whole_team():
    from butler.core.agent_runtime.subagent_tools import register_subagent_tools

    manager = _team_manager()
    runtime = _fake_parent()
    registry = ToolRegistry()
    register_subagent_tools(registry, runtime, manager)

    executor = registry.get("task")
    payload = executor.execute({"prompt": "审一下", "agent": "@backend"})
    assert payload.success is True
    assert payload.metadata["team"] == "backend"
    assert payload.metadata["members"] == ["api-reviewer", "db-reviewer"]


# ---------- 自助分配 ----------


def _router_runtime(reply: str):
    """父 runtime 的模型只用来当调度员：返回给定文本。"""
    runtime = _fake_parent()

    def handler(messages, tools=None, **kwargs):
        return {"content": reply, "tool_calls": [], "stop_reason": "end_turn"}

    runtime.config.llm_call_handler = handler
    return runtime


def test_route_team_picks_by_model():
    manager = _team_manager()
    runtime = _router_runtime('{"agents": ["qa-tester"]}')
    manager.register(
        SubagentDefinition(
            name="qa-tester", description="跑测试", system_prompt="p", team="backend"
        )
    )
    assert manager.route_team("backend", "跑一下回归", parent_runtime=runtime) == ["qa-tester"]


def test_route_team_tolerates_fenced_json_and_extra_text():
    manager = _team_manager()
    reply = '好的，我选：\n```json\n{"agents": ["db-reviewer"]}\n```\n以上。'
    runtime = _router_runtime(reply)
    assert manager.route_team("backend", "看看库表", parent_runtime=runtime) == ["db-reviewer"]


def test_route_team_rejects_unknown_names():
    manager = _team_manager()
    runtime = _router_runtime('{"agents": ["不存在的成员"]}')
    assert manager.route_team("backend", "x", parent_runtime=runtime) == []


def test_plan_team_auto_falls_back_to_score_when_model_garbage():
    manager = _team_manager()
    runtime = _router_runtime("我不知道")
    plan = manager.plan_team("backend", "审接口的返回格式", parent_runtime=runtime, mode="auto")
    assert [name for name, _ in plan] == ["api-reviewer"]


def test_plan_team_all_and_limit():
    manager = _team_manager()
    everyone = manager.plan_team("backend", "随便干点啥", mode="all")
    assert [n for n, _ in everyone] == ["api-reviewer", "db-reviewer"]

    capped = manager.plan_team("backend", "随便干点啥", mode="score", limit=1)
    assert len(capped) == 1


def test_delegate_team_reports_plan():
    manager = _team_manager()
    runtime = _router_runtime('{"agents": ["api-reviewer"]}')
    result = manager.delegate_team("backend", "审接口", parent_runtime=runtime)
    assert result["plan"] == ["api-reviewer"]
    assert result["members"] == ["api-reviewer"]
    assert "库表审查员" not in result["response"]


def test_cli_run_extracts_flags_from_remainder_prompt():
    """prompt 用 REMAINDER，--mode/--limit 必须从里面捞回来。"""
    from butler.cli.subagent_cmd import _split_prompt_flags

    text, overrides = _split_prompt_flags(["改按钮", "--mode", "all", "--limit", "1"])
    assert text == "改按钮"
    assert overrides == {"mode": "all", "limit": "1"}

    text, overrides = _split_prompt_flags(["改按钮", "--mode=score"])
    assert text == "改按钮" and overrides == {"mode": "score"}


# ---------- dsh 插件包里的 agents ----------


def _make_plugin(root: Path, name: str, agents: dict[str, str], enabled=True):
    plugin = root / "plugins" / name
    (plugin / "agents").mkdir(parents=True, exist_ok=True)
    for fname, body in agents.items():
        (plugin / "agents" / fname).write_text(body, encoding="utf-8")
    import json

    (plugin / ".butler-plugin.json").write_text(
        json.dumps({"name": name, "enabled": enabled}), encoding="utf-8"
    )
    return plugin


def test_plugin_agent_dirs_skips_disabled(tmp_path):
    _make_plugin(tmp_path, "logger", {"log.md": "---\nname: log\ndescription: d\n---\nbody"})
    _make_plugin(tmp_path, "off", {"x.md": "---\nname: x\ndescription: d\n---\n"}, enabled=False)
    assert [name for _, name in SubagentManager.plugin_agent_dirs(tmp_path)] == ["logger"]


def test_plugin_agents_get_prefix_and_team(tmp_path):
    _make_plugin(
        tmp_path,
        "logger",
        {
            "log.md": "---\nname: log-doctor\ndescription: 看日志\n---\n你是排障专家",
            "own.md": "---\nname: own-team\ndescription: d\nteam: shared\n---\nbody",
        },
    )
    manager = SubagentManager()
    manager.load_all(project_root=tmp_path)

    prefixed = manager.get_agent("logger-log-doctor")
    assert prefixed is not None
    assert prefixed.team == "logger"  # 没写 team → 归插件同名团队
    assert prefixed.system_prompt.startswith("你是排障专家")
    # 定义里自己写了 team 的以定义为准，前缀照加
    assert manager.get_agent("logger-own-team").team == "shared"
    # 掉落式识别：插件队友可以直接整队
    assert [m.name for m in manager.get_team("logger")] == ["logger-log-doctor"]


def test_plugin_agent_is_dispatchable_by_team(tmp_path):
    _make_plugin(
        tmp_path,
        "logger",
        {"log.md": "---\nname: log-doctor\ndescription: 看日志\n---\nbody"},
    )
    manager = SubagentManager()
    manager.load_all(project_root=tmp_path)
    plan = manager.plan_team("logger", "看下报错", mode="score")
    assert plan == [("logger-log-doctor", "看下报错")]
