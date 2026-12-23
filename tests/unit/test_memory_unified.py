"""记忆子系统统一契约：唯一路径、兼容导出与双轨检索。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from butler.core.agent_memory import AgentMemory as LegacyAgentMemory
from butler.core.memory import memory_engine
from butler.memory import (
    MEMORY_DB_PATH,
    MEMORY_LOG_DIR,
    MEMORY_MD_PATH,
    MEMORY_ROOT,
    AgentMemory,
    LongTermMemory,
    MemoryManager,
    SQLiteLongMemory,
    UnifiedMemoryEngine,
    paths,
)


def test_default_threads_share_canonical_paths(monkeypatch):
    assert paths.MEMORY_DB_PATH == MEMORY_DB_PATH
    assert paths.MEMORY_ROOT == MEMORY_ROOT
    assert LongTermMemory().db_path == MEMORY_DB_PATH
    assert MemoryManager().long_term.db_path == MEMORY_DB_PATH

    agent = AgentMemory(enabled=False)
    assert agent.db_path == MEMORY_DB_PATH
    assert agent.markdown_path == MEMORY_MD_PATH

    sqlite_mem = SQLiteLongMemory()
    assert Path(sqlite_mem.db_path) == MEMORY_DB_PATH

    monkeypatch.setattr(memory_engine, "HybridLinkClient", None)
    hybrid = memory_engine.HybridMemoryManager()
    assert Path(hybrid.root) == MEMORY_ROOT
    assert Path(hybrid.long_term_file) == MEMORY_MD_PATH
    assert Path(hybrid.log_dir) == MEMORY_LOG_DIR


def test_legacy_agent_memory_import_is_same_class():
    assert LegacyAgentMemory is AgentMemory


def test_long_term_memory_self_heals_missing_table(tmp_path):
    memory = LongTermMemory(db_path=str(tmp_path / "fresh.db"))
    mem_id = memory.store("preference", "喜欢喝乌龙茶", {"source": "chat"})
    assert mem_id
    rows = memory.search("乌龙茶")
    assert len(rows) == 1
    assert rows[0]["content"] == "喜欢喝乌龙茶"
    assert rows[0]["metadata"] == {"source": "chat"}


def test_sqlite_long_memory_roundtrip_in_custom_db(tmp_path):
    store = SQLiteLongMemory(db_path=str(tmp_path / "facts.db"))
    store.init()
    try:
        item = memory_engine.LongMemoryItem.new(
            content="Butler 使用 SQLite 记忆",
            id="fact_1",
            metadata={"type": "fact"},
        )
        store.save([item])
        found = store.search("SQLite", 5)
        assert [i.id for i in found] == ["fact_1"]
        exported = store.export_data()
        assert exported == [
            {"id": "fact_1", "content": "Butler 使用 SQLite 记忆", "metadata": {"type": "fact"}}
        ]
        store.delete(["fact_1"])
        assert store.get_recent_history(5) == []
    finally:
        if store._conn:
            store._conn.close()


def test_unified_engine_combines_facts_and_logs_and_skips_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_engine, "HybridLinkClient", None)
    fact_db = SQLiteLongMemory(db_path=str(tmp_path / "facts.db"))
    logs = memory_engine.HybridMemoryManager(root=str(tmp_path / "memory"))
    logs._client = SimpleNamespace(
        call=lambda *a, **k: [
            {"content": "日志命中：用户偏好暗色主题"},
            {"error": "hybrid_memory unavailable"},
        ]
    )
    engine = UnifiedMemoryEngine(fact_db, logs)
    engine.init()
    try:
        engine.save_fact("用户偏好暗色主题", {"kind": "preference"})
        results = engine.unified_search("暗色主题", n=5)
        assert {r["src"] for r in results} == {"fact_db", "logs"}
        assert all("error" not in r and r["content"] for r in results)
        assert any("日志命中" in r["content"] for r in results)
        daily = list((tmp_path / "memory" / "memory").glob("*.md"))
        assert daily and "Fact Synchronized" in daily[0].read_text(encoding="utf-8")
    finally:
        if fact_db._conn:
            fact_db._conn.close()
