"""Butler 记忆子系统统一入口。

职责划分：
- ShortTermMemory：会话内短期上下文（内存）。
- LongTermMemory / MemoryManager：长期事实与偏好（memory 表）。
- AgentMemory：任务经验沉淀与召回（agent_experiences 表 + MEMORY.md）。
- UnifiedMemoryEngine / HybridMemoryManager：兼容旧调用的事实库与日志双轨，
  通过 __getattr__ 懒加载，避免包导入时启动外部 hybrid_memory 进程。
"""

from __future__ import annotations

from butler.memory.agent_memory import AgentMemory
from butler.memory.long_term import LongTermMemory
from butler.memory.manager import MemoryManager
from butler.memory.paths import (
    BUTLER_DATA_DIR,
    MEMORY_DB_PATH,
    MEMORY_LOG_DIR,
    MEMORY_MD_PATH,
    MEMORY_ROOT,
    SYSTEM_DATA_DIR,
    ZVEC_MEMORY_DIR,
)
from butler.memory.short_term import ShortTermMemory

_LAZY = {
    "HybridMemoryManager": "butler.core.memory.memory_engine",
    "UnifiedMemoryEngine": "butler.core.memory.memory_engine",
    "SQLiteLongMemory": "butler.core.memory.memory_engine",
    "LongMemoryItem": "butler.core.memory.memory_engine",
    "AbstractLongMemory": "butler.core.memory.memory_engine",
    "hybrid_memory_manager": "butler.core.memory.memory_engine",
}


def __getattr__(name: str):
    if name in _LAZY:
        import importlib

        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "AgentMemory",
    "LongTermMemory",
    "MemoryManager",
    "ShortTermMemory",
    "BUTLER_DATA_DIR",
    "SYSTEM_DATA_DIR",
    "MEMORY_DB_PATH",
    "MEMORY_ROOT",
    "MEMORY_MD_PATH",
    "MEMORY_LOG_DIR",
    "ZVEC_MEMORY_DIR",
    *_LAZY.keys(),
]
