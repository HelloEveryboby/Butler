"""路径守卫：只允许删除「本来就该由这个软件产生」的位置。

三条线，任何一条不满足就不许碰：

1. **根目录白名单**：只在家目录的配置/缓存/数据目录、Program Files、/Applications、
   /opt 这类位置里删；根目录本身、系统关键目录一律拒绝。
2. **最小深度**：必须比白名单根至少深一层（`~/.config` 能删，`~` 不能）。
3. **软链不逃逸**：解析真实路径后必须仍在同一个白名单根内，避免
   `~/.cache/xxx -> /` 这种指向把删除带出边界。
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

# 永远不许删的东西：即便出现在白名单根底下也拦掉
CRITICAL_NAMES = {
    "windows",
    "system32",
    "syswow64",
    "programdata",
    "users",
    "etc",
    "bin",
    "sbin",
    "lib",
    "lib64",
    "boot",
    "dev",
    "proc",
    "sys",
    "var",
    "usr",
    "opt",
    "home",
    "root",
    "applications",
    "library",
    "system",
    "node_modules",
}

MAX_DEPTH = 6


@dataclass(frozen=True)
class GuardVerdict:
    """一次判定：能不能删、为什么。"""

    ok: bool
    reason: str
    path: str


def _expand(value: str) -> str:
    return os.path.expanduser(os.path.expandvars(value))


def platform_roots(platform: str | None = None) -> list[Path]:
    """当前平台允许删除的白名单根（只返回真实存在的目录）。"""
    platform = platform or sys.platform
    raw: list[str] = []
    if platform == "win32":
        raw = [
            r"%APPDATA%",
            r"%LOCALAPPDATA%",
            r"%PROGRAMDATA%",
            r"%PROGRAMFILES%",
            r"%PROGRAMFILES(X86)%",
        ]
    elif platform == "darwin":
        raw = [
            "~/Library/Application Support",
            "~/Library/Caches",
            "~/Library/Preferences",
            "~/Library/Logs",
            "~/Library/Saved Application State",
            "/Applications",
            "~/Applications",
        ]
    else:
        raw = [
            "~/.config",
            "~/.cache",
            "~/.local/share",
            "~/.local/state",
            "~/.local/bin",
            "/opt",
            "/usr/local/share",
            "/usr/share/applications",
        ]
    roots: list[Path] = []
    for item in raw:
        path = Path(_expand(item))
        if path.exists():
            roots.append(path.resolve())
    return roots


def _is_under(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
    except ValueError:
        return False
    return True


def check(path: str | Path, roots: list[Path] | None = None) -> GuardVerdict:
    """判定一个路径是否允许删除。"""
    raw = str(path or "").strip()
    if not raw:
        return GuardVerdict(False, "空路径", raw)

    if raw.rstrip("/\\") in {"", ".", "..", "~"}:
        return GuardVerdict(False, "拒绝删除根目录或上级目录", raw)

    expanded = Path(_expand(raw))
    if not expanded.is_absolute():
        return GuardVerdict(False, "必须是绝对路径", raw)

    resolved = expanded.resolve()
    roots = [r.resolve() for r in (roots if roots is not None else platform_roots())]

    home = Path.home().resolve()
    if resolved == home or resolved == Path(resolved.anchor):
        return GuardVerdict(False, "拒绝删除家目录或盘符根", raw)

    # 白名单根必须存在且包含目标；deepest 用于判深度
    owner = None
    for root in roots:
        if resolved == root:
            return GuardVerdict(False, f"目标是白名单根本身：{root}", raw)
        if _is_under(resolved, root):
            owner = root if owner is None else max(owner, root, key=lambda p: len(p.parts))
    if owner is None:
        return GuardVerdict(False, "不在允许删除的目录范围内", raw)

    rel_parts = resolved.relative_to(owner).parts
    if len(rel_parts) < 1:
        return GuardVerdict(False, "路径深度不足", raw)
    if len(rel_parts) > MAX_DEPTH:
        return GuardVerdict(False, "路径过深，疑似误判", raw)

    # 软链逃逸已在上面的 resolve() 后判定：解析结果落在根外会直接拒绝，
    # 所以这里只需保证「解析后仍在根内」，无需再单独分支。

    for part in rel_parts:
        if part.lower() in CRITICAL_NAMES:
            return GuardVerdict(False, f"路径包含系统目录名：{part}", raw)

    return GuardVerdict(True, f"可删除（位于 {owner}）", raw)


def is_safe(path: str | Path, roots: list[Path] | None = None) -> bool:
    return check(path, roots).ok
