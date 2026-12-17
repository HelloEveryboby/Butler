"""记忆系统接线的回归测试。

覆盖本轮打通的关键链路：
    1. 写入 / 去重 / 预算归档
    2. 中文检索（二元组）
    3. 沙箱读取
    4. 启动注入（bootstrap 与系统提示）
    5. Agent 工具注册与执行
    6. 压缩后重载长期记忆
    7. dreaming 整合去重与审计
"""

from __future__ import annotations

import pytest

from butler.core.memory.service import MEMORY_MAX_LINES, MemoryService, tokenize


@pytest.fixture()
def memory(tmp_path):
    service = MemoryService(root=tmp_path / "butler_memory")
    service.ensure_dirs()
    return service


# ── 1. 写入 / 去重 / 预算 ──────────────────────────────────────────────


def test_remember_and_dedupe(memory):
    assert memory.remember("用户偏好 pnpm，不用 npm", kind="preference")["status"] == "stored"
    # 标点与空白不同，仍应判为同一条
    assert memory.remember("用户偏好 pnpm, 不用npm", kind="preference")["status"] == "duplicate"
    assert memory.remember("项目部署在 10.0.0.12", kind="fact")["status"] == "stored"
    assert memory.stats()["memory_entries"] == 2


def test_budget_archives_whole_entries(memory):
    for i in range(MEMORY_MAX_LINES + 30):
        memory.remember(f"第 {i} 条事实，用于触发预算归档", kind="fact")

    lines = memory.memory_md.read_text(encoding="utf-8").splitlines()
    assert len([ln for ln in lines if ln.strip()]) <= MEMORY_MAX_LINES
    assert memory.stats()["archived_files"] == 1
    # 归档不能切断条目：每条归档行都应是完整的列表项
    archived = "".join(p.read_text(encoding="utf-8") for p in memory.archive_dir.glob("*.md"))
    assert archived.count("- [") >= 20


# ── 2. 中文检索 ────────────────────────────────────────────────────────


def test_tokenize_chinese_bigram():
    tokens = tokenize("部署 问题")
    assert "部署" in tokens and "问题" in tokens
    assert "deploy" not in tokens


def test_search_finds_chinese_and_daily_logs(memory):
    memory.remember("部署时 8080 端口被占用，改用 8081", kind="lesson")
    memory.daily_append("今天排查了上下文压缩导致的重复工具调用")

    hits = memory.search("部署 端口")
    assert hits and "8080" in hits[0].content

    hits = memory.search("上下文压缩")
    assert hits and hits[0].source == "daily"
    assert hits[0].path.startswith("memory/")


def test_search_returns_nothing_for_unrelated(memory):
    memory.remember("用户偏好暗色主题", kind="preference")
    assert memory.search("量子色动力学") == []


# ── 3. 沙箱读取 ────────────────────────────────────────────────────────


def test_get_is_sandboxed(memory):
    memory.remember("第一条", kind="fact")
    assert "第一条" in memory.get("MEMORY.md")
    with pytest.raises(ValueError):
        memory.get("../../etc/passwd")


# ── 4. 启动注入 ────────────────────────────────────────────────────────


def test_bootstrap_respects_line_budget(memory):
    for i in range(30):
        memory.remember(f"记忆 {i}", kind="fact")
    text = memory.bootstrap(max_lines=10)
    assert "已截断" in text
    assert len(text.splitlines()) <= 13


def test_system_prompt_contains_memory(memory, monkeypatch):
    memory.remember("用户要求所有回答用中文", kind="preference")

    from butler.core.agent_runtime import butler_adapter
    from butler.core.memory import service as memory_module

    monkeypatch.setattr(memory_module, "memory_service", memory)
    bridge = butler_adapter.ButlerAgentBridge(None)
    prompt = bridge._build_system_prompt()
    assert "长期记忆" in prompt
    assert "用户要求所有回答用中文" in prompt


# ── 5. 工具注册与执行 ──────────────────────────────────────────────────


def test_memory_tools_registered_and_executable(memory, monkeypatch, tmp_path):
    from butler.core.agent_runtime import memory_tools
    from butler.core.agent_runtime.builtin_tools import register_builtin_tools
    from butler.core.agent_runtime.tool_registry import ToolRegistry

    monkeypatch.setattr(memory_tools, "_service", lambda: memory)

    registry = ToolRegistry()
    register_builtin_tools(registry, workspace_root=str(tmp_path))
    names = registry.list_names()
    assert {"memory_search", "memory_get", "memory_write"} <= set(names)

    written = registry.execute(
        "memory_write", {"content": "部署脚本在 scripts/deploy.sh", "kind": "fact"}
    )
    assert written.success

    found = registry.execute("memory_search", {"query": "部署脚本"})
    assert found.success and "scripts/deploy.sh" in found.content

    got = registry.execute("memory_get", {"path": "MEMORY.md", "line_start": 1, "num_lines": 5})
    assert got.success and "deploy.sh" in got.content


def test_memory_write_reports_duplicate(memory, monkeypatch):
    from butler.core.agent_runtime import memory_tools

    monkeypatch.setattr(memory_tools, "_service", lambda: memory)
    memory.remember("用户偏好 pnpm", kind="preference")
    result = memory_tools._memory_write({"content": "用户偏好 pnpm", "kind": "preference"})
    assert "已经存在" in result["content"]


# ── 6. 压缩后重载 ──────────────────────────────────────────────────────


def test_compaction_hook_reloads_memory():
    from butler.core.agent_runtime.agent_runtime import AgentConfig, AgentRuntime
    from butler.core.agent_runtime.context_manager import ContextManager
    from butler.core.agent_runtime.event_stream import EventStream
    from butler.core.agent_runtime.permission import PermissionSystem
    from butler.core.agent_runtime.tool_registry import ToolRegistry
    from butler.core.agent_runtime.types import Message

    calls: list[int] = []

    def hook(state):
        calls.append(1)
        state.set_system_prompt("SYSTEM-RELOADED")

    runtime = AgentRuntime(
        config=AgentConfig(system_prompt="old", on_compaction=hook),
        tool_registry=ToolRegistry(),
        permission_system=PermissionSystem(),
        context_manager=ContextManager(token_limit=50, compaction_threshold=0.1),
        event_stream=EventStream(),
    )
    from butler.core.agent_runtime.types import ConversationState

    state = ConversationState([Message(role="system", content="old")])
    for _ in range(40):
        state.append(Message(role="user", content="很长的历史消息" * 20))
    runtime._state = state

    runtime._check_compaction()

    assert calls, "on_compaction 未被调用"
    assert state.messages[0].role == "system"
    assert state.messages[0].content == "SYSTEM-RELOADED"


# ── 7. dreaming 整合 ───────────────────────────────────────────────────


def test_consolidate_dedupes_and_audits(memory):
    first = memory.consolidate("- 决定使用 SQLite FTS5\n- 用户偏好离线优先\n- 决定使用 SQLite FTS5")
    assert first["added"] == 2 and first["duplicate"] == 1
    assert memory.dreams_md.exists() and "记忆整合" in memory.dreams_md.read_text(encoding="utf-8")

    second = memory.consolidate("- 决定使用 SQLite FTS5")
    assert second["added"] == 0 and second["duplicate"] == 1


# ── 8. FTS5 索引层 ────────────────────────────────────────────────────


def test_fts_index_created_and_searchable(memory):
    memory.remember("部署时 8080 端口被占用，改用 8081", kind="lesson")
    memory.daily_append("上下文压缩会丢掉工具调用细节")

    assert memory.index_db.exists()
    # 写入时已增量索引，不需要全量重建
    assert memory.ensure_index() == 0

    hits = memory.search("部署 端口")
    assert hits and "8080" in hits[0].content
    assert hits[0].source == "MEMORY.md"

    hits = memory.search("上下文压缩")
    assert hits and hits[0].source == "daily"


def test_fts_index_picks_up_new_writes(memory):
    memory.search("预热索引")  # 建索引
    memory.daily_append("新增一条：向量索引以后再接")
    assert memory.search("向量索引")


def test_search_still_works_without_index(memory, monkeypatch):
    memory.remember("用户偏好离线优先", kind="preference")
    monkeypatch.setattr(MemoryService, "_index", lambda self: None)  # 模拟无 FTS5
    hits = memory.search("离线优先")
    assert hits and "离线优先" in hits[0].content


def test_index_rebuilds_after_deletion(memory):
    memory.remember("重建索引的验证条目", kind="fact")
    memory.close()
    memory.index_db.unlink()

    fresh = MemoryService(root=memory.root)
    assert fresh.search("重建索引")  # 回退扫文件
    assert fresh.index_db.exists()  # 已自动重建


# ── 9. 压缩前 flush ──────────────────────────────────────────────────


def test_flush_runs_before_compaction(monkeypatch):
    from butler.core.agent_runtime.agent_runtime import AgentConfig, AgentRuntime
    from butler.core.agent_runtime.context_manager import ContextManager
    from butler.core.agent_runtime.event_stream import EventStream
    from butler.core.agent_runtime.permission import PermissionSystem
    from butler.core.agent_runtime.tool_registry import ToolRegistry
    from butler.core.agent_runtime.types import ConversationState, Message

    order: list[str] = []

    runtime = AgentRuntime(
        config=AgentConfig(
            system_prompt="s",
            on_before_compaction=lambda st: order.append("flush"),
            on_compaction=lambda st: (order.append("reload"), st.set_system_prompt("S2")),
        ),
        tool_registry=ToolRegistry(),
        permission_system=PermissionSystem(),
        context_manager=ContextManager(token_limit=50, compaction_threshold=0.1),
        event_stream=EventStream(),
    )
    state = ConversationState([Message(role="system", content="s")])
    for _ in range(40):
        state.append(Message(role="user", content="很长的历史消息" * 20))
    runtime._state = state

    runtime._check_compaction()

    assert order == ["flush", "reload"], f"顺序错误: {order}"


def test_adapter_flush_writes_digest(memory, monkeypatch):
    from butler.core.agent_runtime import butler_adapter
    from butler.core.agent_runtime.types import ConversationState, Message
    from butler.core.memory import service as memory_module

    monkeypatch.setattr(memory_module, "memory_service", memory)
    bridge = butler_adapter.ButlerAgentBridge(None)

    state = ConversationState(
        [
            Message(role="system", content="s"),
            Message(role="user", content="把部署脚本改成幂等的"),
            Message(role="assistant", content="已改为先检查再创建"),
        ]
    )
    bridge._flush_memory_before_compaction(state)

    daily = "".join(p.read_text(encoding="utf-8") for p in memory.log_dir.glob("*.md"))
    assert "压缩前快照" in daily
    assert "幂等" in daily


def test_index_notices_externally_added_files(memory):
    memory.search("预热")
    # 绕过 service 直接落盘（模拟用户手写日志/外部进程写入）
    (memory.log_dir / "2026-01-02.md").write_text(
        "\n- 外部写入：把备份目录改到外置硬盘\n", encoding="utf-8"
    )
    hits = memory.search("外置硬盘")
    assert hits and "外置硬盘" in hits[0].content


def test_force_reindex_rebuilds(memory):
    memory.remember("强制重建的验证条目", kind="fact")
    assert memory.ensure_index() == 0
    assert memory.ensure_index(force=True) == 1


# ── 10. 冲突消解（L4：键 / 作废 / 时效）──────────────────────────────


def test_new_value_supersedes_old(memory):
    memory.remember("包管理用 npm", kind="preference", key="pkg_manager")
    result = memory.remember("包管理用 pnpm", kind="preference", key="pkg_manager")

    assert result["status"] == "stored"
    assert result["superseded"] == 1
    assert memory.stats()["active_entries"] == 1
    assert memory.stats()["superseded_entries"] == 1

    # 默认检索只看到当前有效值
    hits = memory.search("包管理")
    assert len(hits) == 1 and "pnpm" in hits[0].content
    # 历史仍可追溯
    history = memory.search("包管理", include_superseded=True)
    assert any("npm" in h.content and "⊘" in h.content for h in history)


def test_bootstrap_hides_superseded(memory):
    memory.remember("包管理用 npm", kind="preference", key="pkg_manager")
    memory.remember("包管理用 pnpm", kind="preference", key="pkg_manager")

    body = memory.bootstrap()
    assert "包管理用 pnpm" in body
    assert "包管理用 npm" not in body
    assert "⊘" not in body


def test_same_key_same_value_is_duplicate(memory):
    memory.remember("包管理用 pnpm", kind="preference", key="pkg_manager")
    assert memory.remember("包管理用 pnpm", key="pkg_manager")["status"] == "duplicate"
    # 标点差异也算同一条，不应凭空作废
    assert memory.remember("包管理用 pnpm。", key="pkg_manager")["status"] == "duplicate"
    assert memory.stats()["superseded_entries"] == 0


def test_supersede_without_replacement(memory):
    memory.remember("周三晚在客厅投影看片", kind="fact", key="weekly_movie")
    assert memory.supersede("weekly_movie", reason="用户不再固定周三")

    assert memory.search("客厅 投影") == []
    assert "周三晚在客厅投影看片" not in memory.bootstrap()
    assert "作废" in memory.dreams_md.read_text(encoding="utf-8")


def test_entries_without_key_stay_append_only(memory):
    # 没有键的自由条目不应该互相作废（它们本来就是并列事实）
    memory.remember("项目 A 用 MySQL", kind="fact")
    memory.remember("项目 B 用 PostgreSQL", kind="fact")
    assert memory.stats()["active_entries"] == 2


def test_invalid_key_rejected(memory):
    assert memory.remember("x", key="Bad Key!!")["status"] == "error"
    assert memory.stats()["memory_entries"] == 0


def test_parse_entry_roundtrip():
    from butler.core.memory.service import parse_entry

    entry = parse_entry("- [2026-12-16] (preference) [pkg_manager] pnpm 而不是 npm")
    assert entry == {
        "date": "2026-12-16",
        "kind": "preference",
        "key": "pkg_manager",
        "text": "pnpm 而不是 npm",
        "superseded_by": "",
        "status": "active",
    }
    old = parse_entry("- [2025-03-01] (preference) [pkg_manager] npm ⊘ superseded:2026-12-16")
    assert old["status"] == "superseded" and old["superseded_by"] == "2026-12-16"


def test_memory_write_tool_with_key_supersedes(memory, monkeypatch):
    from butler.core.agent_runtime import memory_tools

    monkeypatch.setattr(memory_tools, "_service", lambda: memory)
    memory_tools._memory_write({"content": "部署端口 8080", "kind": "fact", "key": "deploy_port"})
    out = memory_tools._memory_write(
        {"content": "部署端口 8081", "kind": "fact", "key": "deploy_port"}
    )
    assert "同时作废旧值 1 条" in out["content"]

    found = memory_tools._memory_search({"query": "部署端口"})
    assert "8081" in found["content"] and "8080" not in found["content"]

    history = memory_tools._memory_search({"query": "部署端口", "include_history": True})
    assert "8080" in history["content"]
