"""记忆子系统的唯一权威路径定义。

``butler.core.constants`` 里的 ``BUTLER_MEMORY_DIR`` / ``MEMORY_DB`` 是唯一真源：
``memory_service``（MEMORY.md + 每日日志 + FTS 索引）、``AgentMemory``（任务经验）、
``HybridMemoryManager``（对话日志）、``SQLiteLongMemory`` / ``LongTermMemory``（事实库）
全部落在同一个根目录，避免"写的是一处、查的是另一处"。

旧布局（``butler/data/butler_memory``、``butler/data/system_data/long_memory.db``）
只保留 ``LEGACY_*`` 常量，供 ``butler.core.memory.legacy_import`` 一次性搬进权威目录，
不再作为任何写入目标。
"""

from __future__ import annotations

from butler.core.constants import (
    BUTLER_DIR,
    BUTLER_MEMORY_DIR,
    DATA_DIR,
    MEMORY_DB,
    PROJECT_ROOT,
)

# 兼容旧导入名（指向仓库内数据根）
BUTLER_DATA_DIR = BUTLER_DIR / "data"
SYSTEM_DATA_DIR = DATA_DIR / "system_data"

# 权威路径：所有记忆的写入、检索、索引都在同一个根目录
MEMORY_ROOT = BUTLER_MEMORY_DIR
MEMORY_MD_PATH = MEMORY_ROOT / "MEMORY.md"
MEMORY_LOG_DIR = MEMORY_ROOT / "memory"
MEMORY_DB_PATH = MEMORY_DB
ZVEC_MEMORY_DIR = MEMORY_ROOT / "zvec_memory"

# 旧布局（只读，供 legacy_import 一次性搬迁）
LEGACY_MEMORY_ROOT = BUTLER_DATA_DIR / "butler_memory"
LEGACY_MEMORY_MD_PATH = LEGACY_MEMORY_ROOT / "MEMORY.md"
LEGACY_MEMORY_LOG_DIR = LEGACY_MEMORY_ROOT / "memory"
LEGACY_MEMORY_DB_PATH = BUTLER_DATA_DIR / "system_data" / "long_memory.db"

__all__ = [
    "BUTLER_DATA_DIR",
    "SYSTEM_DATA_DIR",
    "MEMORY_DB_PATH",
    "MEMORY_ROOT",
    "MEMORY_MD_PATH",
    "MEMORY_LOG_DIR",
    "ZVEC_MEMORY_DIR",
    "LEGACY_MEMORY_ROOT",
    "LEGACY_MEMORY_MD_PATH",
    "LEGACY_MEMORY_LOG_DIR",
    "LEGACY_MEMORY_DB_PATH",
    "PROJECT_ROOT",
]
