#!/usr/bin/env python3
"""把 Textual 导出的 SVG 渲染成 PNG 截图，并修掉字体问题。

Textual 的 `App.export_screenshot()` 产出的 SVG 里写死了 `Fira Code`：

    @font-face { font-family:"Fira Code"; src: local(...), url(https://cdnjs...) }
    .terminal-xxx-matrix { font-family: Fira Code, monospace; font-size:20px }

本机没装 Fira Code、headless 环境也拿不到 CDN，浏览器就 fallback 到
DejaVu Sans Mono。于是中文字符落到某个非等宽后备字体上，宽度对不上
Textual 写死的 `textLength`，只能把所有 `<text>` 加 `lengthAdjust`
硬压或者干脆叠字 —— 截图中英风格不统一、中文忽宽忽窄，就是这么来的。

这个脚本做三件事：
1. 删掉指向 CDN 的 `@font-face`（离线必然失败，留着还会卡首屏）；
2. 把字体换成系统里真实存在的等宽 CJK 字体（默认 Noto Sans Mono CJK SC，
   汉字与拉丁都是等宽，且汉字宽 = 2×拉丁，正好对上终端的两列栅格）；
3. 把每段文字拆成逐字符 `<text>`，居中放进各自的格子里，不再拉伸字形。

用法：
    python3 scripts/tui_shot.py in.svg -o out.png
    python3 scripts/tui_shot.py in.svg -o out.png --font "WenQuanYi Zen Hei Mono" --scale 2
"""

from __future__ import annotations

import argparse
import html
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

DEFAULT_FONT = "Noto Sans Mono CJK SC"

# 有 textLength 才需要重排；title 那种居中文本原样保留
_TEXT_RE = re.compile(r"<text\b([^>]*)>(.*?)</text>", re.S)
_ATTR_RE = re.compile(r'([\w-]+)="([^"]*)"')
_FONT_FACE_RE = re.compile(r"@font-face\s*\{[^}]*\}\s*")
_MATRIX_FONT_RE = re.compile(r"(font-family:\s*)Fira Code,\s*monospace;")


def cell_width(ch: str) -> int:
    """终端里这个字符占几列。"""
    if not ch:
        return 0
    if unicodedata.combining(ch):
        return 0
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 2
    return 1


def cells(text: str) -> int:
    return sum(cell_width(c) for c in text)


def rewrite_font(svg: str, font: str) -> str:
    """去掉 CDN 字体，把等宽字体换成 font。"""
    svg = _FONT_FACE_RE.sub("", svg)
    stack = f'"{font}", "DejaVu Sans Mono", monospace;'
    svg = _MATRIX_FONT_RE.sub(lambda m: m.group(1) + stack, svg)
    # 兜底：万一 rich 改了写法
    svg = svg.replace("font-family: Fira Code, monospace;", f"font-family: {stack}")
    return svg


def is_block(ch: str) -> bool:
    """方块/制表符：必须左对齐并撑满格子，居中会在拼接处露缝。"""
    o = ord(ch)
    return 0x2580 <= o <= 0x259F or 0x2500 <= o <= 0x257F


def _segments(svg: str) -> list[tuple[dict, str]]:
    out = []
    for m in _TEXT_RE.finditer(svg):
        attrs = dict(_ATTR_RE.findall(m.group(1)))
        if "textLength" not in attrs:
            continue
        raw = html.unescape(re.sub(r"<[^>]+>", "", m.group(2)))
        out.append((attrs, raw))
    return out


def probe_cell(svg: str) -> float:
    """从所有段落里量出"一格多少像素"，取中位数，避免个别段落算偏。"""
    ratios = []
    for attrs, raw in _segments(svg):
        chars = [c for c in raw if cell_width(c) > 0]
        n = sum(cell_width(c) for c in chars)
        if n:
            ratios.append(float(attrs["textLength"]) / n)
    if not ratios:
        return 12.2
    ratios.sort()
    return ratios[len(ratios) // 2]


def split_glyphs(svg: str, latin_ratio: float = 0.60205) -> tuple[str, int]:
    """把每段文字拆成逐字符，按"真实终端占几列"重新摆位。

    不能整体缩放：Textual 的 `textLength` 是按 Fira Code 的度量给的，而本机
    DejaVu Sans Mono 的 advance 是 0.60205em、Noto CJK 的汉字是 1.0em，三者比例
    不同，任何单一 font-size 都会让其中一种错位。

    也不完全信 `textLength`：Textual 8.2.8 里 `Input.placeholder` 的中文被按
    每字 1 列算（真机看没问题，因为它把整串交给终端去排，终端自己按双宽画），
    但导出 SVG 时就写成了 1 列宽 —— 照着画会把汉字压扁、字距对不上。所以这里
    统一按"每格 = 中位数格宽"推进：汉字走 2 格、拉丁走 1 格，和真终端一致。

    字号统一按"一格宽 / 拉丁 advance"算（≈20.3px，和原来 20px 基本一致），
    汉字落进 2 格槽里居中，两侧各留一点白。**不要为了让汉字填满而放大字号**：
    字一超过行高，就会顶出 Textual 写在 clip-path 里的行框，标题和标签会被切掉一半。
    """
    if latin_ratio <= 0:
        latin_ratio = 0.60205
    m = re.search(r"line-height:\s*([\d.]+)px", svg)
    line_h = float(m.group(1)) if m else 24.4
    cap = line_h * 0.88
    cell = probe_cell(svg)

    rewritten = 0

    def repl(m: re.Match[str]) -> str:
        nonlocal rewritten
        attrs = dict(_ATTR_RE.findall(m.group(1)))
        if "textLength" not in attrs:
            return m.group(0)

        raw = html.unescape(re.sub(r"<[^>]+>", "", m.group(2)))
        chars = [c for c in raw if cell_width(c) > 0]
        if not chars or not raw.strip():
            return m.group(0)

        base_x = float(attrs.get("x") or 0)
        y = attrs.get("y") or "0"
        cls = attrs.get("class")
        fill = attrs.get("fill")
        clip = attrs.get("clip-path")

        out: list[str] = []
        x = base_x
        for ch in chars:
            w = cell_width(ch)
            slot = w * cell
            if ch.strip():
                size = min(cell / latin_ratio, cap)
                piece = [f'y="{y}"', f'font-size="{size:.2f}"']
                if is_block(ch):
                    piece += [f'x="{x:.2f}"', 'text-anchor="start"']
                else:
                    piece += [f'x="{x + slot / 2:.2f}"', 'text-anchor="middle"']
                if cls:
                    piece.insert(0, f'class="{cls}"')
                if fill:
                    piece.append(f'fill="{fill}"')
                if clip:
                    piece.append(f'clip-path="{clip}"')
                out.append(
                    "<text " + " ".join(piece) + ">" + html.escape(ch, quote=False) + "</text>"
                )
            x += slot
        rewritten += 1
        return "".join(out)

    return _TEXT_RE.sub(repl, svg), rewritten


def find_chromium() -> str | None:
    for name in ("chromium", "chromium-browser", "google-chrome", "chrome"):
        path = shutil.which(name)
        if path:
            return path
    for path in ("/usr/local/bin/chromium", "/usr/bin/chromium", "/Applications/Google Chrome.app"):
        if Path(path).exists():
            return path
    return None


def fatten_clip(svg: str, pad: float = 3.0) -> str:
    """把每行的 clip 框上下各放宽一点。

    Textual 的 clip 框正好等于行高，换字体后字形的 ascent 略有差异，
    标题这类大字号就会顶到框外被切掉。放宽只影响截图观感。
    """

    def fix_rect(block: str) -> str:
        def bump(m: re.Match[str]) -> str:
            tag = m.group(0)
            y = float(re.search(r'y="([\d.]+)"', tag).group(1))
            h = float(re.search(r'height="([\d.]+)"', tag).group(1))
            tag = re.sub(r'y="[\d.]+"', 'y="%.2f"' % (y - pad), tag, count=1)
            return re.sub(r'height="[\d.]+"', 'height="%.2f"' % (h + pad * 2), tag, count=1)

        return re.sub(r"<rect[^>]*>", bump, block)

    return re.sub(r"<clipPath[^>]*>.*?</clipPath>", lambda m: fix_rect(m.group(0)), svg, flags=re.S)


def render(svg_path: Path, png_path: Path, font: str, scale: int, width: int, height: int) -> None:
    svg = svg_path.read_text(encoding="utf-8")
    svg = rewrite_font(svg, font)
    svg = fatten_clip(svg)
    svg, count = split_glyphs(svg)
    tmp = svg_path.with_suffix(".shot.svg")
    tmp.write_text(svg, encoding="utf-8")

    chromium = find_chromium()
    if not chromium:
        print(f"没找到 chromium，中间文件留在这里：{tmp}", file=sys.stderr)
        raise SystemExit(2)

    subprocess.run(
        [
            chromium,
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            f"--force-device-scale-factor={scale}",
            "--hide-scrollbars",
            f"--window-size={width},{height}",
            f"--screenshot={png_path}",
            f"file://{tmp}",
        ],
        check=True,
        capture_output=True,
    )
    tmp.unlink(missing_ok=True)
    print(f"{png_path}  ({font}, 重排 {count} 段)")


def main() -> None:
    ap = argparse.ArgumentParser(description="Textual SVG → 字体正确的 PNG")
    ap.add_argument("svg", type=Path)
    ap.add_argument("-o", "--out", type=Path)
    ap.add_argument("--font", default=DEFAULT_FONT)
    ap.add_argument("--scale", type=int, default=2)
    ap.add_argument("--width", type=int, default=1120)
    ap.add_argument("--height", type=int, default=760)
    args = ap.parse_args()

    out = args.out or args.svg.with_suffix(".png")
    render(args.svg, out, args.font, args.scale, args.width, args.height)


if __name__ == "__main__":
    main()
