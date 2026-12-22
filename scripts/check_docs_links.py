#!/usr/bin/env python3
"""文档体检：断链 / 未登记 / 归档未标状态 / 失效图片。

用法：
    python3 scripts/check_docs_links.py

退出码 0 表示干净；1 表示有问题（会逐条打印）。CI 与 pre-commit 都可以直接调。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
INDEX = DOCS / "index.md"
SKIP_DIRS = {"node_modules", ".git", "__pycache__", "build", "dist", "lib_external"}

LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
IMG_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")


def md_files() -> list[Path]:
    out: list[Path] = []
    for path in ROOT.rglob("*.md"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        out.append(path)
    return sorted(out)


def check_links(files: list[Path]) -> list[str]:
    problems: list[str] = []
    for path in files:
        text = path.read_text(encoding="utf-8", errors="ignore")
        rel = path.relative_to(ROOT)
        for match in LINK_RE.finditer(text):
            target = match.group(1)
            if target.startswith(("http://", "https://", "mailto:", "#", "tel:")):
                continue
            link = target.split("#", maxsplit=1)[0]
            if not link:
                continue
            resolved = (path.parent / link).resolve()
            if not resolved.exists():
                problems.append(f"断链  {rel} -> {target}")
    return problems


def check_registered(files: list[Path]) -> list[str]:
    if not INDEX.exists():
        return [f"缺少唯一目录 {INDEX.relative_to(ROOT)}"]
    index_text = INDEX.read_text(encoding="utf-8")
    problems: list[str] = []
    for path in files:
        if DOCS not in path.parents or path == INDEX:
            continue
        name = path.relative_to(DOCS).as_posix()
        if name not in index_text:
            problems.append(f"未登记  docs/{name}（请在 docs/index.md 里加一行）")
    return problems


def check_archive_banner() -> list[str]:
    problems: list[str] = []
    archive = DOCS / "archive"
    if not archive.exists():
        return problems
    for path in sorted(archive.glob("*.md")):
        if path.name == "README.md":
            continue
        head = path.read_text(encoding="utf-8", errors="ignore")[:200]
        if "已归档" not in head:
            problems.append(f"缺状态  {path.relative_to(ROOT)}（开头要写「已归档 + 以谁为准」）")
    return problems


def check_images(files: list[Path]) -> list[str]:
    problems: list[str] = []
    for path in files:
        text = path.read_text(encoding="utf-8", errors="ignore")
        for match in IMG_RE.finditer(text):
            src = match.group(1)
            if src.startswith(("http://", "https://", "data:")):
                continue
            if not (path.parent / src).resolve().exists():
                problems.append(f"图失效  {path.relative_to(ROOT)} -> {src}")
    return problems


def main() -> int:
    files = md_files()
    groups = {
        "链接": check_links(files),
        "登记": check_registered(files),
        "归档": check_archive_banner(),
        "图片": check_images(files),
    }
    total = sum(len(v) for v in groups.values())
    for title, items in groups.items():
        if items:
            print(f"[{title}] {len(items)} 项")
            for item in items:
                print("  " + item)
    if total:
        print(f"\n共 {total} 项待处理；{len(files)} 篇 Markdown 已扫描。")
        return 1
    print(f"文档体检通过：{len(files)} 篇 Markdown，无断链、无未登记、图片齐全。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
