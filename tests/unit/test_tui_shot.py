"""截图脚本的纯函数测试：字体替换 + 逐字符重排。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import tui_shot  # noqa: E402

SAMPLE = """<svg><style>
    @font-face {
        font-family: "Fira Code";
        src: url("https://cdnjs.cloudflare.com/ajax/libs/firacode/6.2.0/woff2/x.woff2");
    }
    .terminal-1-matrix {
        font-family: Fira Code, monospace;
        font-size: 20px;
        line-height: 24.4px;
    }
</style>
<text class="terminal-1-r1" x="12.2" y="20" textLength="24.4">命令</text>
<text class="terminal-1-r2" x="12.2" y="44.4" textLength="24.4">ab</text>
</svg>"""


def test_cell_width_counts_wide_chars_as_two():
    assert tui_shot.cell_width("a") == 1
    assert tui_shot.cell_width("中") == 2
    assert tui_shot.cell_width("★") == 1  # U+2605 是窄字符


def test_is_block_covers_box_drawing():
    assert tui_shot.is_block("█")
    assert tui_shot.is_block("▅")
    assert tui_shot.is_block("│")
    assert not tui_shot.is_block("A")
    assert not tui_shot.is_block("中")


def test_rewrite_font_drops_cdn_and_swaps_family():
    out = tui_shot.rewrite_font(SAMPLE, "DejaVu Sans Mono")
    assert "cdnjs" not in out
    assert "@font-face" not in out
    assert "DejaVu Sans Mono" in out
    assert "Fira Code, monospace" not in out


def test_probe_cell_ignores_wide_char_inflation():
    # 两段都是 12.2/列，中位数仍是 12.2
    assert tui_shot.probe_cell(SAMPLE) == 12.2


def test_split_glyphs_advances_two_cells_for_chinese():
    out, count = tui_shot.split_glyphs(SAMPLE)
    assert count == 2
    xs = [float(x) for x in __import__("re").findall(r'x="([\d.]+)"', out)]
    assert len(xs) == 4
    # 第一行两个汉字：中心分别在 12.2+12.2、12.2+36.6
    assert xs[0] == 24.4
    assert xs[1] == 48.8
    # 第二行两个字母：中心在 12.2+6.1、12.2+18.3
    assert xs[2] == 18.3
    assert xs[3] == 30.5


def test_split_glyphs_caps_font_size_to_line_height():
    out, _ = tui_shot.split_glyphs(SAMPLE)
    sizes = [float(s) for s in __import__("re").findall(r'font-size="([\d.]+)"', out)]
    assert sizes
    assert max(sizes) <= 24.4 * 0.88 + 1e-6


def test_split_glyphs_keeps_unstyled_text_untouched():
    out, count = tui_shot.split_glyphs(SAMPLE)
    assert count == 2
    assert out.count("<text") == 4
