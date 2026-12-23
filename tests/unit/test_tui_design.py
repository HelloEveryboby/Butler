"""TUI 视觉层：纯函数 + 无头挂载冒烟。

设计层能单测的部分全部抠成纯函数（进度条、曲线、格式化），终端相关的那部分用
Textual 的 ``run_test`` 真挂载一次——只断言「组件在、主题生效、按键有反应」，
不去比对像素，那种测试改一次配色就红。
"""

from __future__ import annotations

import pytest

from butler.tui.design import (
    compact,
    fmt_ms,
    heat,
    segment_bar,
    shorten_home,
    sparkline,
)


def test_segment_bar_clamps_and_rounds():
    assert segment_bar(0, 10) == "░" * 10
    assert segment_bar(1, 10) == "▓" * 10
    assert segment_bar(0.5, 10) == "▓" * 5 + "░" * 5
    assert segment_bar(2, 10) == "▓" * 10  # 越界夹紧，不越界撑破布局
    assert segment_bar(-1, 10) == "░" * 10


def test_segment_bar_keeps_one_block_for_tiny_ratios():
    # 1% 也要看得见一格，否则用户以为「没有进度」
    assert segment_bar(0.001, 12) == "▓" + "░" * 11
    assert segment_bar(0.0, 12) == "░" * 12


def test_segment_bar_width_guard():
    assert segment_bar(0.5, 0) == "▓"


def test_sparkline_empty_and_flat():
    assert sparkline([]) == ""
    assert sparkline([0.3]) == "▄"
    assert set(sparkline([0.2, 0.2, 0.2])) == {"▄"}


def test_sparkline_orders_by_value():
    line = sparkline([0.1, 0.5, 1.0])
    assert line[0] < line[1] < line[2]


def test_sparkline_keeps_last_window():
    line = sparkline([1, 2, 3, 4], width=2)
    assert len(line) == 2


def test_compact():
    assert compact(999) == "999"
    assert compact(1234) == "1.2k"
    assert compact(1_000_000) == "1.0M"


def test_fmt_ms_is_honest_about_unknown():
    assert fmt_ms(None) == "—"  # 没数据就不写 0ms
    assert fmt_ms(0.42) == "420ms"
    assert fmt_ms(2.5) == "2.5s"
    assert fmt_ms(90) == "1m30s"


def test_shorten_home():
    assert shorten_home("/home/user/Music", home="/home/user") == "~/Music"
    assert shorten_home("/opt/data", home="/home/user") == "/opt/data"


def test_heat_thresholds():
    assert heat(0.1) == "success"
    assert heat(0.75) == "warning"
    assert heat(0.95) == "error"


pytest.importorskip("textual")


def test_app_mounts_with_brand_and_status():
    """真挂载一次：主题生效、顶栏底部都在、统计能进状态行。"""
    import asyncio

    from butler.tui.main import ButlerTUI

    async def scenario():
        app = ButlerTUI()
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            assert app.theme == "butler-claude"
            assert app.query_one("BrandBar") is not None
            # 侧栏收进 /view 命令：控件还在（内部导航状态要它），但不上屏
            sidebar = app.query_one("#sidebar")
            assert sidebar.styles.display == "none"
            app.stats.record(0.42)
            await pilot.pause()
            line = app.query_one("StatusLine").render().plain
            assert "⌘ 1" in line
            assert "对话" in line

    asyncio.run(scenario())


def test_shortcuts_panel_opens_and_closes():
    """F1 与「空输入时按 ?」都要能开面板，Esc 关掉。"""
    import asyncio

    from butler.tui.main import ButlerTUI

    async def scenario():
        app = ButlerTUI()
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            await pilot.press("f1")
            await pilot.pause()
            assert app.screen.__class__.__name__ == "ShortcutsScreen"
            await pilot.press("escape")
            await pilot.pause()
            assert app.screen.__class__.__name__ != "ShortcutsScreen"

            # 输入框里单独一个 ? 也应打开（字符不会被吞掉）
            await pilot.click("#chat-input")
            await pilot.press("question_mark")
            await pilot.pause()
            assert app.screen.__class__.__name__ == "ShortcutsScreen"

    asyncio.run(scenario())


def test_chat_messages_use_claude_prefixes():
    """消息前缀是 > / ⏺ / ⎿，工具输出的续行要缩进，否则多行输出会顶到最左边。"""
    import asyncio

    from butler.tui.main import ButlerTUI

    async def scenario():
        app = ButlerTUI()
        async with app.run_test(size=(110, 34)) as pilot:
            await pilot.pause()
            app._append_chat("/help 试试", "user")
            app._append_chat("第一行\n第二行", "system")
            await pilot.pause()
            texts = [
                child.render().plain
                for child in app.query_one("#chat-output").children
                if hasattr(child, "render")
            ]
            body = "\n".join(texts)
            assert "> /help 试试" in body
            assert "└ 第一行" in body
            assert "  第二行" in body  # 续行缩进对齐

    asyncio.run(scenario())


def test_view_command_switches_and_escape_returns():
    """没有侧栏了，13 个视图靠 /view 进；esc 必须能回对话。"""
    import asyncio

    from butler.tui.main import ButlerTUI

    async def scenario():
        app = ButlerTUI()
        async with app.run_test(size=(110, 34)) as pilot:
            await pilot.pause()
            app._handle_slash_command("/view 记忆")
            await pilot.pause()
            assert app.current_view == "memory"
            assert app.stats.view == "记忆"
            assert "返回对话" in app.query_one("#hint-line").render().plain

            await pilot.press("escape")
            await pilot.pause()
            assert app.current_view == "chat"

            app._handle_slash_command("/view")
            await pilot.pause()
            body = "\n".join(
                child.render().plain
                for child in app.query_one("#chat-output").children
                if hasattr(child, "render")
            )
            assert "仪表板" in body and "/view dashboard" in body

    asyncio.run(scenario())
