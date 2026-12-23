"""卸载隔离区：删除先搬家，后悔能搬回来。

Geek 这类工具删掉就是删掉，注册表项没了只能重装。Butler 的做法是：

    ~/.butler(或 data/)/quarantine/uninstall-20261222-201500-ab12/
        manifest.json          # 原路径、大小、类型、来自哪个软件、什么时间
        payload/home/user/.config/xxx/...

文件是 **move** 过来的，不占双份空间（同一分区就是改 inode）；
注册表项在 Windows 上导出成 `.reg` 放在同一个目录里。
「彻底删除」才是真正 rmtree，且必须显式调用。
"""

from __future__ import annotations

import json
import shutil
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from butler.core.constants import DATA_DIR


@dataclass
class QuarantineItem:
    """一条被隔离的记录。"""

    id: str
    reason: str
    created_at: float
    root: str
    entries: list[dict] = field(default_factory=list)  # {origin, stored, size, kind}
    restored_at: float | None = None
    purged_at: float | None = None

    @property
    def size(self) -> int:
        return sum(int(e.get("size") or 0) for e in self.entries)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["size"] = self.size
        data["created_text"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(self.created_at))
        return data


def quarantine_root() -> Path:
    return Path(DATA_DIR) / "quarantine"


class Quarantine:
    """隔离区的读写实现。"""

    def __init__(self, base: Path | str | None = None) -> None:
        self.base = Path(base) if base else quarantine_root()
        self.base.mkdir(parents=True, exist_ok=True)

    # ── 写入 ────────────────────────────────────────────────

    def new_batch(self, reason: str) -> QuarantineItem:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        qid = f"uninstall-{stamp}-{uuid.uuid4().hex[:4]}"
        root = self.base / qid
        (root / "payload").mkdir(parents=True, exist_ok=True)
        item = QuarantineItem(id=qid, reason=reason, created_at=time.time(), root=str(root))
        self._save(item)
        return item

    def put(self, item: QuarantineItem, origin: str | Path, kind: str = "file") -> dict:
        """把一个文件/目录搬进隔离区，返回条目描述。"""
        src = Path(origin)
        if not src.exists() and not src.is_symlink():
            return {"origin": str(src), "stored": "", "size": 0, "kind": kind, "skipped": True}
        size = _size_of(src)
        safe_name = str(src).lstrip("/\\").replace(":", "_").replace("\\", "/")
        dest = Path(item.root) / "payload" / safe_name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            dest = dest.with_name(dest.name + f".{uuid.uuid4().hex[:4]}")
        shutil.move(str(src), str(dest))
        entry = {"origin": str(src), "stored": str(dest), "size": size, "kind": kind}
        item.entries.append(entry)
        self._save(item)
        return entry

    def add_registry_backup(self, item: QuarantineItem, origin: str, reg_file: Path) -> dict:
        """记录一条注册表导出（文件已由 registry 层写好）。"""
        entry = {
            "origin": origin,
            "stored": str(reg_file),
            "size": reg_file.stat().st_size if reg_file.exists() else 0,
            "kind": "registry",
        }
        item.entries.append(entry)
        self._save(item)
        return entry

    # ── 读取 ────────────────────────────────────────────────

    def list(self, limit: int = 30) -> list[QuarantineItem]:
        items: list[QuarantineItem] = []
        for manifest in sorted(self.base.glob("*/manifest.json"), reverse=True)[:limit]:
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
                items.append(QuarantineItem(**data))
            except (OSError, ValueError, TypeError):
                continue
        return items

    def get(self, qid: str) -> QuarantineItem | None:
        manifest = self.base / qid / "manifest.json"
        if not manifest.exists():
            return None
        try:
            return QuarantineItem(**json.loads(manifest.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return None

    # ── 还原 / 清除 ─────────────────────────────────────────

    def restore(self, qid: str) -> dict:
        """把隔离区里的东西搬回原位；原位已存在则不覆盖。"""
        item = self.get(qid)
        if item is None:
            return {"status": "error", "message": f"找不到隔离记录：{qid}"}
        restored, skipped = [], []
        for entry in item.entries:
            origin = Path(entry["origin"])
            stored = Path(entry["stored"]) if entry.get("stored") else None
            if entry.get("kind") == "registry" or stored is None:
                skipped.append(
                    {"origin": str(origin), "reason": "注册表导出不能自动还原，请手动导入 .reg"}
                )
                continue
            if origin.exists():
                skipped.append({"origin": str(origin), "reason": "原位已有同名文件，没覆盖"})
                continue
            if not stored.exists():
                skipped.append({"origin": str(origin), "reason": "隔离区里的副本已丢失"})
                continue
            origin.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(stored), str(origin))
            restored.append(str(origin))
        item.restored_at = time.time()
        self._save(item)
        return {
            "status": "ok",
            "restored": restored,
            "skipped": skipped,
            "count": len(restored),
        }

    def purge(self, qid: str) -> dict:
        """彻底删除一条隔离记录（不可恢复）。"""
        item = self.get(qid)
        if item is None:
            return {"status": "error", "message": f"找不到隔离记录：{qid}"}
        root = Path(item.root)
        # 只允许删自己 base 下的东西
        try:
            root.relative_to(self.base)
        except ValueError:
            return {"status": "error", "message": "隔离记录路径异常，拒绝删除"}
        shutil.rmtree(root, ignore_errors=True)
        return {"status": "ok", "removed": qid}

    # ── 内部 ────────────────────────────────────────────────

    def _save(self, item: QuarantineItem) -> None:
        path = Path(item.root) / "manifest.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(item), ensure_ascii=False, indent=2), encoding="utf-8")


def _size_of(path: Path) -> int:
    if path.is_file() and not path.is_symlink():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    try:
        for entry in path.rglob("*"):
            if entry.is_file() and not entry.is_symlink():
                try:
                    total += entry.stat().st_size
                except OSError:
                    continue
    except OSError:
        return total
    return total
