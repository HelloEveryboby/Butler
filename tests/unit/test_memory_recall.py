"""统一记忆召回（memory_recall）回归测试。

覆盖用户诉求：聊天窗口删了，仍然能按类型 / 时间 / 关键词召回偏好、事实、
任务记录与每日记忆；且所有记忆层落在同一个权威目录（不再写到 butler/data）。
"""

from __future__ import annotations

import sqlite3
import time

from butler.core.memory.recall import TYPES, normalize_types, recall
from butler.core.memory.service import MemoryService
from butler.memory.agent_memory import AgentMemory


def _build(tmp_path):
    root = tmp_path / "butler_memory"
    service = MemoryService(root=root)
    service.ensure_dirs()
    agent = AgentMemory(
        db_path=str(root / "long_memory.db"),
        markdown_path=str(root / "MEMORY.md"),
    )
    return root, service, agent


def test_recall_spans_four_memory_types(tmp_path):
    root, service, agent = _build(tmp_path)
    service.remember("用户偏好：所有文档用中文写", kind="preference", key="user.doc_lang")
    service.remember("项目部署在 10.0.0.12 的 8081 端口", kind="fact")
    service.daily_append("今天把周报模板改成中文 Markdown 格式")
    task_id = agent.remember(
        "把周报导出成 PDF", "已导出 docs/weekly.pdf，中文排版正常", "completed", ["bash", "write"]
    )
    assert task_id

    hits = recall("中文 周报", service=service, agent_memory=agent, k=10)
    by_type = {h["type"]: h for h in hits}
    assert "preference" in by_type and "weekly" not in by_type["preference"]["text"]
    assert "preference" in by_type and by_type["preference"]["ref"].startswith("mem://MEMORY.md#L")
    assert "daily" in by_type and by_type["daily"]["ref"].startswith("mem://memory/")
    assert "task" in by_type
    assert any(h["ref"] == f"mem://task/{task_id}" for h in hits)
    for hit in hits:
        assert hit["type"] in TYPES
        assert hit["ref"].startswith("mem://")
        assert hit["score"] >= 0

    # 事实类（knowledge）也能按类型召回
    facts = recall("部署 端口", types="knowledge", service=service, agent_memory=agent)
    assert facts and all(h["type"] == "knowledge" for h in facts)
    assert "10.0.0.12" in facts[0]["text"]


def test_recall_type_filter_and_time_range(tmp_path):
    _, service, agent = _build(tmp_path)
    service.remember("用户偏好：回答先给结论", kind="preference")
    old = int(time.mktime((2026, 1, 2, 10, 0, 0, 0, 0, -1)))
    recent = int(time.time())
    conn = sqlite3.connect(str(agent.db_path))
    with conn:
        conn.execute(
            "INSERT INTO agent_experiences (task, summary, tools, status, created_at) VALUES (?,?,?,?,?)",
            ("整理旧文档", "旧文档归档到 archive/2026", "bash", "completed", old),
        )
        conn.execute(
            "INSERT INTO agent_experiences (task, summary, tools, status, created_at) VALUES (?,?,?,?,?)",
            ("整理新文档", "新文档归档到 archive/2027", "bash", "completed", recent),
        )
    conn.close()

    only_task = recall("文档", types="task", service=service, agent_memory=agent, k=10)
    assert only_task and all(h["type"] == "task" for h in only_task)
    assert len({h["ref"] for h in only_task}) == 2

    window = recall(
        "文档",
        types="task",
        since="2026-01-01",
        until="2026-01-03",
        service=service,
        agent_memory=agent,
    )
    assert len(window) == 1 and "archive/2026" in window[0]["text"]

    after = recall("文档", types="task", since="2026-06-01", service=service, agent_memory=agent)
    assert len(after) == 1 and "archive/2027" in after[0]["text"]

    # 时间过滤对 preference（MEMORY.md 条目日期 = 今天）同样生效
    assert (
        recall("结论", types="preference", until="2020-01-01", service=service, agent_memory=agent)
        == []
    )
    assert recall("结论", types="preference", service=service, agent_memory=agent)


def test_normalize_types_aliases():
    assert normalize_types("all") == set(TYPES)
    assert normalize_types(None) == set(TYPES)
    assert normalize_types("preference,task_history") == {"preference", "task"}
    assert normalize_types(["daily_memory", "fact"]) == {"daily", "knowledge"}
    assert normalize_types("unknown-token") == set(TYPES)


def test_recall_survives_chat_window_deletion(tmp_path):
    """删掉聊天窗口（话题会话文件）后，四类记忆仍能召回。"""
    from butler.core.topic_sessions import TopicSessionManager

    _, service, agent = _build(tmp_path)
    service.remember("用户偏好：周报用中文写", kind="preference")
    service.daily_append("完成了周报中文排版")
    agent.remember("生成周报", "已生成 weekly.md", "completed", ["write"])

    topics_path = tmp_path / "topic_sessions.json"
    sessions = TopicSessionManager(path=topics_path)
    session, _action = sessions.route("生成周报")
    sessions.record(session.session_id, [{"role": "user", "content": "生成周报"}])
    sessions.save()
    assert topics_path.exists()

    # 用户「删除了聊天窗口」：会话文件被删掉
    topics_path.unlink()
    assert not topics_path.exists()

    hits = recall("周报", service=service, agent_memory=agent, k=10)
    assert {h["type"] for h in hits} >= {"preference", "daily", "task"}


def test_paths_converge_on_single_canonical_root():
    from butler.core import constants
    from butler.memory import paths
    from butler.memory.long_term import LongTermMemory

    assert paths.MEMORY_ROOT == constants.BUTLER_MEMORY_DIR
    assert paths.MEMORY_MD_PATH == constants.BUTLER_MEMORY_DIR / "MEMORY.md"
    assert paths.MEMORY_LOG_DIR == constants.BUTLER_MEMORY_DIR / "memory"
    assert paths.MEMORY_DB_PATH == constants.MEMORY_DB
    assert paths.MEMORY_DB_PATH.parent == paths.MEMORY_ROOT

    agent = AgentMemory(enabled=False)
    assert agent.db_path == constants.MEMORY_DB
    assert agent.markdown_path == constants.BUTLER_MEMORY_DIR / "MEMORY.md"
    assert LongTermMemory().db_path == constants.MEMORY_DB


def test_agent_lesson_lands_in_same_memory_md_and_is_recallable(tmp_path):
    """路径统一后：AgentMemory 的经验写入 canonical MEMORY.md，能被 FTS 检索与统一召回命中。"""
    root, service, agent = _build(tmp_path)
    agent.remember("给宣传片做封面", "产出了 16:9 与 9:16 两版封面", "completed", ["image_edit"])
    hits = service.search("封面")
    assert hits and hits[0].path == "MEMORY.md"
    rows = recall("封面", types="task", service=service, agent_memory=agent)
    assert any(
        h["ref"].startswith("mem://MEMORY.md#L") or h["ref"].startswith("mem://task/") for h in rows
    )


def test_memory_recall_tool_registered_and_executable(tmp_path, monkeypatch):
    from butler.core.agent_runtime import memory_tools
    from butler.core.agent_runtime.builtin_tools import register_builtin_tools
    from butler.core.agent_runtime.tool_registry import ToolRegistry

    _, service, agent = _build(tmp_path)
    service.remember("用户偏好：所有脚本用 Python 3.12", kind="preference")
    agent.remember("跑单元测试", "pytest 全绿 122 条", "completed", ["bash"])

    monkeypatch.setattr(memory_tools, "_service", lambda: service)
    monkeypatch.setattr(memory_tools, "_agent_memory", lambda: agent)

    registry = ToolRegistry()
    register_builtin_tools(registry, workspace_root=str(tmp_path))
    assert "memory_recall" in registry.list_names()

    found = registry.execute("memory_recall", {"query": "单元测试 Python", "types": "all"})
    assert found.success
    assert "mem://" in found.content and "task" in found.content
    assert found.content.count("Python") >= 1


def test_legacy_import_moves_old_layout_into_canonical(tmp_path, monkeypatch):
    from butler.core.memory import legacy_import

    canonical = tmp_path / "data" / "butler_memory"
    legacy_root = tmp_path / "butler" / "data" / "butler_memory"
    (legacy_root / "memory").mkdir(parents=True)
    legacy_md = legacy_root / "MEMORY.md"
    legacy_md.write_text(
        "- [2026-12-20] (preference) [doc.lang] 文档统一用中文\n"
        "- [2026-12-21] (lesson) [completed · bash] 旧任务 → 旧结论\n",
        encoding="utf-8",
    )
    (legacy_root / "memory" / "2026-12-20.md").write_text(
        "\n### 10:00:00\n旧对话：把端口改成 8081\n", encoding="utf-8"
    )
    legacy_db = tmp_path / "butler" / "data" / "system_data" / "long_memory.db"
    legacy_db.parent.mkdir(parents=True)
    conn = sqlite3.connect(str(legacy_db))
    with conn:
        conn.execute(
            "CREATE TABLE agent_experiences (id INTEGER PRIMARY KEY, task TEXT, summary TEXT, tools TEXT, status TEXT, created_at REAL)"
        )
        conn.execute(
            "INSERT INTO agent_experiences (task, summary, tools, status, created_at) VALUES ('旧任务A','旧结论A','bash','completed',1766000000)"
        )
    conn.close()

    monkeypatch.setattr(legacy_import, "BUTLER_MEMORY_DIR", canonical)
    monkeypatch.setattr(legacy_import, "MEMORY_MD_PATH", canonical / "MEMORY.md")
    monkeypatch.setattr(legacy_import, "MEMORY_DB_PATH", canonical / "long_memory.db")
    monkeypatch.setattr(legacy_import, "MEMORY_LOG_DIR", canonical / "memory")
    monkeypatch.setattr(legacy_import, "LEGACY_MEMORY_MD_PATH", legacy_md)
    monkeypatch.setattr(legacy_import, "LEGACY_MEMORY_LOG_DIR", legacy_root / "memory")
    monkeypatch.setattr(legacy_import, "LEGACY_MEMORY_DB_PATH", legacy_db)

    service = MemoryService(root=canonical)
    report = legacy_import.import_legacy_memory(service)
    assert report["status"] == "done"
    assert report["md_imported"] == 2
    assert report["db_copied"] is True
    assert (canonical / "long_memory.db").exists()
    assert (canonical / "memory" / "2026-12-20.md").exists()

    migrated_agent = AgentMemory(
        db_path=str(canonical / "long_memory.db"), markdown_path=str(canonical / "MEMORY.md")
    )
    hits = recall("中文 端口", service=service, agent_memory=migrated_agent)
    assert {h["type"] for h in hits} >= {"preference", "daily"}

    old = recall("旧任务 旧结论", service=service, agent_memory=migrated_agent)
    assert "task" in {h["type"] for h in old}
    assert any(h["ref"].startswith("mem://task/") for h in old)

    # 幂等：第二次直接跳过
    assert legacy_import.import_legacy_memory(service)["status"] == "already"


def test_ui_api_exposes_memory_recall():
    from butler.core import ui_api

    assert "memory/recall" in ui_api.UI_ACTIONS


# ---------------------------------------------------------------------------
# 第二轮优化：每轮自动召回 / 分数校准 / 写入去噪 / 遗忘入口
# ---------------------------------------------------------------------------


def test_recall_scores_are_calibrated_across_sources(tmp_path):
    """不同来源原始分数量纲不同，校准后统一落在 (0, 1] 且可比较。"""
    _, service, agent = _build(tmp_path)
    service.remember("用户偏好：交付前先跑单测", kind="preference")
    service.daily_append("今天跑了单测并修了两个用例")
    agent.remember("跑单测", "pytest 单测全绿", "completed", ["bash"])

    hits = recall("单测", service=service, agent_memory=agent, k=10)
    assert hits
    for hit in hits:
        assert 0.0 < hit["score"] <= 1.0
    assert abs(max(h["score"] for h in hits) - 1.0) < 1e-6


def test_format_for_prompt_block_covers_four_types(tmp_path):
    from butler.core.memory.recall import format_for_prompt_block

    _, service, agent = _build(tmp_path)
    service.remember("用户偏好：周报先给结论", kind="preference", key="report.style")
    service.remember("周报模板放在 docs/weekly.md", kind="fact")
    service.daily_append("今天把周报模板改成了中文")
    agent.remember("写周报", "产出 docs/weekly.md", "completed", ["write"])

    block = format_for_prompt_block("周报怎么写", limit=8, service=service, agent_memory=agent)
    assert block.startswith("以下是相关的长期记忆")
    for label in ("用户偏好", "历史任务经验", "长期事实", "每日记忆"):
        assert label in block
    assert (
        format_for_prompt_block(
            "完全无关的量子色动力学词", limit=5, service=service, agent_memory=None
        )
        == ""
    )


def test_bridge_injects_unified_recall_block(tmp_path):
    """主聊天链路每轮注入的不再只有任务经验，还带出偏好/事实/日志。"""
    from butler.core.agent_runtime.butler_adapter import ButlerAgentBridge
    from butler.core.agent_runtime.types import Message, ToolCall

    root, service, agent = _build(tmp_path)
    service.remember("用户偏好：回答先给结论，部署前先确认端口", kind="preference")

    class _FakeLogs:
        def __init__(self):
            self.entries = []

        def add_daily_log(self, content):
            self.entries.append(content)

    class _FakeButler:
        def __init__(self):
            self.config = {"agent": {"memory": True, "memory_limit": 3, "topic_windows": False}}
            self.long_memory = type("LM", (), {"logs": _FakeLogs()})()

        def ui_print(self, *a, **k):
            pass

    class _FakeRuntime:
        def __init__(self):
            self.seen_messages = []
            self.state = type(
                "State",
                (),
                {
                    "messages": [
                        Message(
                            role="assistant",
                            content="",
                            tool_calls=[ToolCall(id="c1", name="bash", arguments={})],
                        )
                    ]
                },
            )()

        def run(self, user_input, initial_messages=None, **kwargs):
            self.seen_messages = list(initial_messages or [])
            return {"response": "完成", "stop_reason": "end_turn", "events": []}

    bridge = ButlerAgentBridge(_FakeButler(), enabled=True, echo_assistant=False)
    bridge._memory = AgentMemory(
        db_path=str(root / "long_memory.db"), markdown_path=str(root / "MEMORY.md")
    )
    bridge._memory.remember("部署网站到服务器", "用 nginx 部署成功", "completed", ["bash"])
    runtime = _FakeRuntime()
    bridge._runtime = runtime
    bridge.run("部署网站前要注意什么")

    systems = [m.content for m in runtime.seen_messages if m.role == "system"]
    assert any("用户偏好" in s and "历史任务经验" in s and "部署" in s for s in systems)


def test_agent_memory_filters_chatter_and_dedupes(tmp_path):
    _, service, agent = _build(tmp_path)
    assert agent.remember("你好", "你好呀", "completed", []) is None
    assert agent.remember("ok", "好的", "completed", []) is None
    assert agent.remember("嗯", "嗯嗯", "completed", []) is None

    first = agent.remember("部署网站到服务器", "用 nginx 部署成功", "completed", ["bash"])
    again = agent.remember("部署网站到服务器", "用  nginx  部署成功", "completed", ["bash"])
    assert first and again is None
    assert agent.stats()["count"] == 1
    md = (tmp_path / "butler_memory" / "MEMORY.md").read_text(encoding="utf-8")
    assert md.count("部署网站到服务器") == 1


def test_memory_forget_tool_supersedes_preference_and_deletes_task(tmp_path, monkeypatch):
    from butler.core.agent_runtime import memory_tools
    from butler.core.agent_runtime.builtin_tools import register_builtin_tools
    from butler.core.agent_runtime.tool_registry import ToolRegistry

    _, service, agent = _build(tmp_path)
    service.remember("包管理用 npm", kind="preference", key="pkg_manager")
    service.remember("包管理用 pnpm", kind="preference", key="pkg_manager")
    task_id = agent.remember("安装前端依赖", "pnpm install 成功", "completed", ["bash"])

    monkeypatch.setattr(memory_tools, "_service", lambda: service)
    monkeypatch.setattr(memory_tools, "_agent_memory", lambda: agent)

    registry = ToolRegistry()
    register_builtin_tools(registry, workspace_root=str(tmp_path))
    assert "memory_forget" in registry.list_names()

    # 没有 key/task_id 时给出明确错误
    bad = registry.execute("memory_forget", {})
    assert not bad.success

    res = registry.execute("memory_forget", {"key": "pkg_manager", "reason": "改用 bun"})
    assert res.success and "pkg_manager" in res.content
    leftovers = recall("包管理", types="preference", service=service, agent_memory=agent)
    assert all("pnpm" not in h["text"] for h in leftovers)

    res2 = registry.execute("memory_forget", {"task_id": task_id})
    assert res2.success and f"#{task_id}" in res2.content
    assert all(
        h["ref"] != f"mem://task/{task_id}"
        for h in recall("前端依赖", types="task", service=service, agent_memory=agent)
    )


def test_ui_api_memory_forget(tmp_path, monkeypatch):
    from butler.core import ui_api
    from butler.core.memory import service as service_mod

    root, service, _agent = _build(tmp_path)
    service.remember("主题用暗色", kind="preference", key="ui.theme")
    monkeypatch.setattr(service_mod, "memory_service", service)

    assert "memory/forget" in ui_api.UI_ACTIONS
    result = ui_api._memory_forget({"key": "ui.theme"})
    assert result["success"] is True and result["superseded"] == 1
    assert ui_api._memory_forget({"key": "ui.theme"})["success"] is False
