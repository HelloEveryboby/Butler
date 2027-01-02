"""一次性旧布局搬迁：把 ``butler/data/butler_memory`` 搬进权威目录 ``data/butler_memory``。

历史原因，记忆曾被写在两个地方：

- 权威目录 ``data/butler_memory``（memory_service → MEMORY.md + 每日日志 + FTS 索引）
- 旧目录 ``butler/data/butler_memory``（AgentMemory 的经验 + HybridMemoryManager 的对话日志）
  以及旧库 ``butler/data/system_data/long_memory.db``（agent_experiences / tasks / memory 表）

本模块只在**默认权威目录**上运行，且写完标记文件后不再重复执行：

1. 旧 ``long_memory.db`` → 权威 ``data/butler_memory/long_memory.db``（sqlite backup，不覆盖已存在）；
2. 旧 ``MEMORY.md`` 的生效条目 → 逐条 ``memory_service.remember``（自动去重、自动归档）；
3. 旧 ``memory/*.md`` 每日日志 → 缺失的整文件复制，同日的把旧文件里没有的行追加到权威文件。

幂等：重复调用直接返回 ``already``；``force=True`` 可强制重跑（仍然逐条去重）。
"""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any

from butler.core.constants import BUTLER_MEMORY_DIR
from butler.memory.paths import (
    LEGACY_MEMORY_DB_PATH,
    LEGACY_MEMORY_LOG_DIR,
    LEGACY_MEMORY_MD_PATH,
    MEMORY_DB_PATH,
    MEMORY_LOG_DIR,
    MEMORY_MD_PATH,
)

logger = logging.getLogger(__name__)

MARKER_NAME = ".legacy_import.json"


def _same_root(a: Path | str, b: Path | str) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return False


def _copy_sqlite(src: Path, dst: Path) -> bool:
    """用 sqlite backup API 复制（源库可能正被持有），不覆盖已存在的目标库。"""
    if not src.is_file() or dst.exists():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        source = sqlite3.connect(str(src))
        target = sqlite3.connect(str(dst))
        with target:
            source.backup(target)
        source.close()
        target.close()
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("复制旧记忆库失败，退回文件拷贝：%s", exc)
        try:
            shutil.copy2(src, dst)
            return True
        except Exception:  # noqa: BLE001
            return False


def _import_memory_md(service: Any, legacy_md: Path) -> int:
    """把旧 MEMORY.md 的生效条目逐条写进权威 MEMORY.md（去重与预算交给 service）。"""
    if not legacy_md.is_file():
        return 0
    from butler.core.memory.service import parse_entry

    imported = 0
    for line in legacy_md.read_text(encoding="utf-8", errors="ignore").splitlines():
        entry = parse_entry(line)
        if not entry or entry.get("status") != "active":
            continue
        text = (entry.get("text") or "").strip()
        if not text:
            continue
        kind = entry.get("kind") or "fact"
        # lesson 行（AgentMemory 写的任务经验）方括号里是「[status · tools]」，不是 key，绝不带 key 导入
        key = (entry.get("key") or None) if kind in ("preference", "fact", "decision") else None
        result = service.remember(text, kind=kind, source="legacy_import", key=key)
        if result.get("status") == "error" and key:
            result = service.remember(text, kind=kind, source="legacy_import")
        if result.get("status") == "stored":
            imported += 1
    return imported


def _import_daily_logs(legacy_dir: Path, target_dir: Path) -> dict[str, int]:
    """把旧每日日志搬进权威目录：缺的整文件复制，同日的只追加旧文件里没有的行。"""
    stats = {"copied": 0, "merged": 0, "skipped": 0}
    if not legacy_dir.is_dir():
        return stats
    target_dir.mkdir(parents=True, exist_ok=True)
    for src in sorted(legacy_dir.glob("*.md")):
        dst = target_dir / src.name
        old_text = src.read_text(encoding="utf-8", errors="ignore")
        if not dst.exists():
            try:
                shutil.copy2(src, dst)
                stats["copied"] += 1
            except OSError:
                stats["skipped"] += 1
            continue
        current = dst.read_text(encoding="utf-8", errors="ignore")
        missing = [ln for ln in old_text.splitlines() if ln.strip() and ln not in current]
        if missing:
            with dst.open("a", encoding="utf-8") as f:
                f.write("\n" + "\n".join(missing) + "\n")
            stats["merged"] += 1
        else:
            stats["skipped"] += 1
    return stats


def import_legacy_memory(service: Any = None, *, force: bool = False) -> dict[str, Any]:
    """把旧布局的记忆一次性搬进权威目录。

    只在 ``service.root`` 指向默认权威目录 ``data/butler_memory`` 时执行；
    测试或自定义根目录直接返回 ``skipped``，不会碰真实数据。
    """
    if service is None:
        from butler.core.memory.service import memory_service as service

    root = Path(getattr(service, "root", BUTLER_MEMORY_DIR))
    if not _same_root(root, BUTLER_MEMORY_DIR):
        return {"status": "skipped", "reason": "non-default memory root"}

    marker = root / MARKER_NAME
    if marker.is_file() and not force:
        return {"status": "already", "marker": str(marker)}

    legacy_md = LEGACY_MEMORY_MD_PATH
    legacy_logs = LEGACY_MEMORY_LOG_DIR
    legacy_db = LEGACY_MEMORY_DB_PATH

    report: dict[str, Any] = {
        "status": "done",
        "db_copied": False,
        "md_imported": 0,
        "logs": {},
        "schema_ok": False,
    }
    if not (legacy_md.is_file() or legacy_logs.is_dir() or legacy_db.is_file()):
        report["status"] = "nothing_to_import"
    else:
        try:
            root.mkdir(parents=True, exist_ok=True)
            report["db_copied"] = _copy_sqlite(legacy_db, Path(MEMORY_DB_PATH))
            report["md_imported"] = _import_memory_md(service, legacy_md)
            report["logs"] = _import_daily_logs(legacy_logs, Path(MEMORY_LOG_DIR))
            if Path(MEMORY_MD_PATH).exists():
                service.ensure_index(force=True)
        except Exception as exc:  # noqa: BLE001
            logger.warning("旧记忆搬迁失败（不影响新记忆读写）：%s", exc)
            return {"status": "error", "error": str(exc)}

    # 权威库首次创建时把 users / tasks / packages / memory 表补齐（与 doctor 走同一套迁移）
    try:
        from butler.core.db_migrations import DatabaseMigrationRunner

        DatabaseMigrationRunner(str(MEMORY_DB_PATH)).run_migrations()
        report["schema_ok"] = True
    except Exception as exc:  # noqa: BLE001
        logger.warning("权威记忆库迁移失败（不影响旧表读写）：%s", exc)

    try:
        marker.write_text(
            json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), **report}, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError as exc:
        logger.debug("写入旧记忆搬迁标记失败（不影响结果）：%s", exc)
    return report


__all__ = ["import_legacy_memory", "MARKER_NAME"]
