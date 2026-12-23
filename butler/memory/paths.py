"""记忆子系统的唯一权威路径定义。

历史上 SQLiteLongMemory / HybridMemoryManager 曾使用 butler/core/data 与
项目根 data/ 下的另一份副本，导致记忆读写在两处分裂。所有记忆实现都从
这里取路径，兼容旧数据仍由 memory_migration 负责导入。
"""
from __future__ import annotations

from pathlib import Path

from butler.core.constants import PROJECT_ROOT

BUTLER_DATA_DIR = PROJECT_ROOT / "butler" / "data"
SYSTEM_DATA_DIR = BUTLER_DATA_DIR / "system_data"
MEMORY_DB_PATH = SYSTEM_DATA_DIR / "long_memory.db"
MEMORY_ROOT = BUTLER_DATA_DIR / "butler_memory"
MEMORY_MD_PATH = MEMORY_ROOT / "MEMORY.md"
MEMORY_LOG_DIR = MEMORY_ROOT / "memory"
ZVEC_MEMORY_DIR = SYSTEM_DATA_DIR / "zvec_memory"

__all__ = [
    "BUTLER_DATA_DIR",
    "SYSTEM_DATA_DIR",
    "MEMORY_DB_PATH",
    "MEMORY_ROOT",
    "MEMORY_MD_PATH",
    "MEMORY_LOG_DIR",
    "ZVEC_MEMORY_DIR",
]
