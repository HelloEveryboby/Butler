#!/usr/bin/env python3
"""把 butler/core/music/ui 的三个文件合成一个可双击的 HTML。

为什么还要单文件版：发给别人、放到 U 盘、离线演示时，最省事的就是「一个文件，
双击就开」。播不了曲库（没有后端），但界面、交互、拖拽试听都在——等于一个能看
能点的设计稿，也是播放器出问题时的对照物。

    python scripts/build_music_standalone.py 音乐播放器.html
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_DIR = ROOT / "butler" / "core" / "music" / "ui"


def build(target: Path) -> Path:
    html = (UI_DIR / "index.html").read_text(encoding="utf-8")
    css = (UI_DIR / "app.css").read_text(encoding="utf-8")
    js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    html = html.replace(
        '<link rel="stylesheet" href="app.css" />',
        f"<style>\n{css}\n</style>",
    )
    html = html.replace('<script src="app.js"></script>', f"<script>\n{js}\n</script>")
    html = html.replace(
        "<title>AURA · Butler 音乐</title>",
        "<title>AURA · Butler 音乐（离线单文件版）</title>",
    )
    target.write_text(html, encoding="utf-8")
    return target


def main(argv: list[str]) -> int:
    target = Path(argv[1]) if len(argv) > 1 else ROOT / "音乐播放器.html"
    if not target.is_absolute():
        target = Path.cwd() / target
    build(target)
    size = target.stat().st_size
    print(f"生成 {target}（{size / 1024:.1f} KB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
