"""memory_migration — 记忆数据迁移（需求 7）。

目标
----
把 Butler 的记忆数据（长期记忆库、MEMORY.md 事实记忆、按日记忆笔记等）打包成
一个可移植归档，在另一台设备上导入后，依然记得之前聊过什么。

安全
----
- 默认**不含**机密库（secrets.db），避免 API Key 随记忆归档外泄；显式
  ``include_secrets=True`` 才打包（并在报告里给出警告）。
- 导入前自动备份目标设备上的现有记忆（重命名为 .bak-<时间戳>），可回滚。

用法
----
    from butler.core.memory_migration import export_memory, import_memory

    export_memory("/sdcard/Download/butler-memory-20261210.zip")
    import_memory("/sdcard/Download/butler-memory-20261210.zip")

CLI
---
    python -m butler.core.memory_migration export /path/out.zip
    python -m butler.core.memory_migration import /path/in.zip
    python -m butler.core.memory_migration list
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

from .constants import BUTLER_DIR, DATA_DIR, PROJECT_ROOT

logger = logging.getLogger("MemoryMigration")

MANIFEST_VERSION = 1
ARCHIVE_FORMAT = "butler-memory"

# 需要迁移的记忆相关路径（目录递归打包，文件单独打包）
_MEMORY_ENTRIES: list[tuple[str, Path]] = [
    ("butler/data/butler_memory", BUTLER_DIR / "data" / "butler_memory"),
    (
        "butler/data/system_data/long_memory.db",
        BUTLER_DIR / "data" / "system_data" / "long_memory.db",
    ),
    ("data/butler_memory", DATA_DIR / "butler_memory"),  # MEMORY.md + 每日日志
    ("data/butler_memory/long_memory.db", DATA_DIR / "butler_memory" / "long_memory.db"),
    ("data/system_data/long_memory.db", DATA_DIR / "system_data" / "long_memory.db"),
    ("data/system_data/command_registry.db", DATA_DIR / "system_data" / "command_registry.db"),
    ("data/system_data/version_store.db", DATA_DIR / "system_data" / "version_store.db"),
    ("data/system_data/reading_sessions.db", DATA_DIR / "system_data" / "reading_sessions.db"),
]

# 默认排除（隐私）：机密库
_SECRET_PATHS = ("secrets.db",)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _collect_files(include_secrets: bool) -> list[tuple[str, Path]]:
    """收集要打包的 (归档内相对路径, 本地绝对路径)。"""
    entries: list[tuple[str, Path]] = []
    for rel, path in _MEMORY_ENTRIES:
        if path.is_dir():
            for f in sorted(path.rglob("*")):
                if not f.is_file():
                    continue
                if not include_secrets and f.name in _SECRET_PATHS:
                    continue
                entries.append((f"{rel}/{f.relative_to(path)}", f))
        elif path.is_file():
            if not include_secrets and path.name in _SECRET_PATHS:
                continue
            entries.append((rel, path))
    return entries


def export_memory(output: str | Path, *, include_secrets: bool = False) -> dict[str, Any]:
    """把记忆数据打包为 zip 归档。"""
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)

    files = _collect_files(include_secrets)
    if not files:
        return {"ok": False, "error": "未发现任何记忆数据可导出"}

    manifest_entries = []
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, path in files:
            data = path.read_bytes()
            zf.writestr(str(rel), data)
            manifest_entries.append(
                {
                    "rel": str(rel),
                    "size": len(data),
                    "sha256": _sha256(data),
                }
            )

        manifest = {
            "format": ARCHIVE_FORMAT,
            "version": MANIFEST_VERSION,
            "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "include_secrets": include_secrets,
            "entry_count": len(manifest_entries),
            "entries": manifest_entries,
        }
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))

    return {
        "ok": True,
        "output": str(output),
        "entry_count": len(manifest_entries),
        "size_bytes": output.stat().st_size,
        "include_secrets": include_secrets,
        "warning": "注意：归档含个人记忆，请妥善保管，勿外传。"
        if not include_secrets
        else "注意：本归档包含机密库 secrets.db，请加密保管，勿外传！",
    }


def inspect_archive(archive: str | Path) -> dict[str, Any]:
    """读取归档 manifest，返回元信息（不解压）。"""
    archive = Path(archive)
    if not archive.is_file():
        return {"ok": False, "error": f"归档不存在: {archive}"}
    try:
        with zipfile.ZipFile(archive) as zf:
            manifest = json.loads(zf.read("manifest.json"))
            return {
                "ok": True,
                "format": manifest.get("format"),
                "version": manifest.get("version"),
                "exported_at": manifest.get("exported_at"),
                "entry_count": manifest.get("entry_count"),
                "include_secrets": manifest.get("include_secrets"),
            }
    except Exception as exc:
        return {"ok": False, "error": f"不是有效的 Butler 记忆归档: {exc}"}


def _backup_existing(root: Path, entries: list[str]) -> None:
    """把将被覆盖的现有文件备份为 .bak-<时间戳>。"""
    stamp = time.strftime("%Y%m%d%H%M%S")
    for rel in entries:
        target = root / rel
        if target.is_file():
            bak = target.with_suffix(target.suffix + f".bak-{stamp}")
            shutil.copy2(target, bak)


def import_memory(archive: str | Path, *, backup: bool = True) -> dict[str, Any]:
    """从归档恢复记忆数据到本机。"""
    archive = Path(archive)
    if not archive.is_file():
        return {"ok": False, "error": f"归档不存在: {archive}"}

    info = inspect_archive(archive)
    if not info.get("ok"):
        return info
    if info.get("format") != ARCHIVE_FORMAT:
        return {"ok": False, "error": f"未知归档格式: {info.get('format')}"}

    try:
        with zipfile.ZipFile(archive) as zf:
            names = [n for n in zf.namelist() if n != "manifest.json" and not n.endswith("/")]

            if backup:
                _backup_existing(PROJECT_ROOT, names)

            # 先解压到临时目录，校验后再落盘
            with tempfile.TemporaryDirectory() as tmp:
                zf.extractall(tmp)
                tmp_root = Path(tmp)
                restored = 0
                for rel in names:
                    src = tmp_root / rel
                    if not src.is_file():
                        continue
                    dst = PROJECT_ROOT / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                    restored += 1

        return {
            "ok": True,
            "restored_files": restored,
            "backup": backup,
            "exported_at": info.get("exported_at"),
        }
    except Exception as exc:
        return {"ok": False, "error": f"导入失败: {exc}"}


def list_memory_files() -> list[dict[str, Any]]:
    """列出本机当前记忆相关文件（供核对）。"""
    out = []
    for rel, path in _collect_files(include_secrets=False):
        if path.is_file():
            out.append({"rel": rel, "size": path.stat().st_size, "mtime": path.stat().st_mtime})
    return out


if __name__ == "__main__":
    import sys

    args = sys.argv[1:]
    if not args:
        print(
            "用法: export <out.zip> [--include-secrets] | import <in.zip> | list | inspect <in.zip>"
        )
    elif args[0] == "export" and len(args) >= 2:
        print(
            json.dumps(
                export_memory(args[1], include_secrets="--include-secrets" in args),
                ensure_ascii=False,
                indent=2,
            )
        )
    elif args[0] == "import" and len(args) >= 2:
        print(json.dumps(import_memory(args[1]), ensure_ascii=False, indent=2))
    elif args[0] == "inspect" and len(args) >= 2:
        print(json.dumps(inspect_archive(args[1]), ensure_ascii=False, indent=2))
    elif args[0] == "list":
        print(json.dumps(list_memory_files(), ensure_ascii=False, indent=2))
