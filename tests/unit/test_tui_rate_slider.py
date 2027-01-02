"""TUI 语速进度条：设置→语音页签与朗读面板里的滑块都能调、能同步、能落盘。

真挂载 ButlerTUI 用 Textual 的 run_test 跑交互（按键/点击/拖拽/回车输入），
不比对像素，只断言「控件在、键鼠有反应、两处滑块同步、Changed 冒到 App」。
落盘函数在这里换成记账替身，避免把仓库里的 config.yaml 改掉。
"""

from __future__ import annotations

import asyncio

import pytest

from butler.core.reading.rate import load_default_rate, rate_from_ratio

pytest.importorskip("textual")


def _run(scenario) -> None:
    asyncio.run(scenario())


def test_settings_voice_tab_mounts_progress_bar_slider_and_tabs_are_separate(monkeypatch):
    import butler.tui.mixins.events as events_mod
    from butler.tui.main import ButlerTUI
    from butler.tui.widgets import RateSlider

    saved: list[float] = []
    monkeypatch.setattr(events_mod, "save_default_rate", lambda v: (saved.append(v), v)[1])

    async def scenario():
        app = ButlerTUI()
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            app._handle_slash_command("/view 设置")
            await pilot.pause()
            tabs = app.query_one("#view-settings Tabs")

            # 主题页签只有说明文字，没有语速条
            tabs.active = "tab-theme"
            await pilot.pause()
            await pilot.pause()
            assert not app.query("#settings-rate")
            assert "主题" in app.query_one("#settings-content").children[0].render().plain

            # 切到语音页签：进度条式滑块出现、拿到焦点，初始值来自配置
            tabs.active = "tab-voice"
            await pilot.pause()
            await pilot.pause()
            slider = app.query_one("#settings-rate", RateSlider)
            assert isinstance(slider, RateSlider)
            assert slider.value == load_default_rate()
            assert slider.step == 0.005 and slider.decimals == 3
            assert app.focused is slider

            plain = slider.render().plain
            assert "语速" in plain
            assert "▓" in plain and "░" in plain
            assert f"{slider.value:.3f}x" in plain

            # 再切走、切回来还能重新挂出滑块（不残留旧控件/重名 id）
            tabs.active = "tab-storage"
            await pilot.pause()
            await pilot.pause()
            assert not app.query("#settings-rate")
            tabs.active = "tab-voice"
            await pilot.pause()
            await pilot.pause()
            assert len(app.query("#settings-rate")) == 1
            assert saved == []

    _run(scenario)


def test_slider_arrows_click_drag_and_persist(monkeypatch):
    import butler.tui.mixins.events as events_mod
    from butler.tui.main import ButlerTUI
    from butler.tui.widgets import RateSlider

    saved: list[float] = []
    monkeypatch.setattr(events_mod, "save_default_rate", lambda v: (saved.append(v), v)[1])

    async def scenario():
        app = ButlerTUI()
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            app._handle_slash_command("/view 设置")
            await pilot.pause()
            app.query_one("#view-settings Tabs").active = "tab-voice"
            await pilot.pause()
            await pilot.pause()
            slider = app.query_one("#settings-rate", RateSlider)
            width = slider.track_width
            slider.set_value(1.0, notify=False)
            await pilot.pause()

            # ←/→ 调 0.005，↑/↓ 跨 0.01，PgUp/PgDn 跨 0.05
            await pilot.press("right")
            await pilot.pause()
            assert slider.value == 1.005
            assert saved[-1] == 1.005
            assert "1.005" in app.status_message

            await pilot.press("up")
            await pilot.pause()
            assert slider.value == 1.015

            await pilot.press("pageup")
            await pilot.pause()
            assert slider.value == 1.065

            await pilot.press("pagedown")
            await pilot.press("down")
            await pilot.press("left")
            await pilot.pause()
            assert slider.value == 1.0

            await pilot.press("home")
            await pilot.pause()
            assert slider.value == 0.5
            count = len(saved)
            await pilot.press("left")  # 已在最小端，值不变就不重复落盘
            await pilot.pause()
            assert slider.value == 0.5 and len(saved) == count

            await pilot.press("end")
            await pilot.pause()
            assert slider.value == 2.0
            assert slider.render().plain.count("▓") == width
            assert "2.000x" in slider.render().plain

            # 点进度条：最左一格 → 0.500x，最右一格 → 2.000x，中间按格子比例定位
            await pilot.click(slider, offset=(slider.track_start, 0))
            await pilot.pause()
            assert slider.value == 0.5
            await pilot.click(slider, offset=(slider.track_start + width - 1, 0))
            await pilot.pause()
            assert slider.value == 2.0
            await pilot.click(slider, offset=(slider.track_start + 11, 0))
            await pilot.pause()
            assert slider.value == rate_from_ratio(11 / (width - 1))
            assert saved[-1] == slider.value

            # 按住拖动：从第 2 格一路滑到第 20 格，再拖出最右端夹到 2.000x
            await pilot.mouse_down(slider, offset=(slider.track_start + 2, 0))
            await pilot.pause()
            assert slider.value == rate_from_ratio(2 / (width - 1))
            await pilot.hover(slider, offset=(slider.track_start + 20, 0))
            await pilot.pause()
            assert slider.value == rate_from_ratio(20 / (width - 1))
            await pilot.mouse_up(slider, offset=(slider.track_start + width + 5, 0))
            await pilot.pause()
            assert slider.value == 2.0
            assert saved[-1] == 2.0

    _run(scenario)


def test_slider_enter_edits_exact_three_decimal_value(monkeypatch):
    import butler.tui.mixins.events as events_mod
    from butler.tui.main import ButlerTUI
    from butler.tui.widgets import RateSlider

    saved: list[float] = []
    monkeypatch.setattr(events_mod, "save_default_rate", lambda v: (saved.append(v), v)[1])

    async def scenario():
        app = ButlerTUI()
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            app._handle_slash_command("/view 设置")
            await pilot.pause()
            app.query_one("#view-settings Tabs").active = "tab-voice"
            await pilot.pause()
            await pilot.pause()
            slider = app.query_one("#settings-rate", RateSlider)
            slider.set_value(1.0, notify=False)
            await pilot.pause()

            # 回车 → 进入输入状态，预填当前值；直接敲数字整段替换
            await pilot.press("enter")
            await pilot.pause()
            assert slider.editing
            assert "[1.000" in slider.render().plain
            await pilot.press("1", ".", "2", "3", "4")
            await pilot.pause()
            assert "1.234" in slider.render().plain
            await pilot.press("enter")
            await pilot.pause()
            assert not slider.editing
            assert slider.value == 1.235  # 按 0.005 步进吸附
            assert saved[-1] == 1.235
            assert slider.render().plain.endswith("1.235x")

            # Esc 只退出输入、不冒到全局把视图切回对话
            await pilot.press("enter")
            await pilot.press("9")
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()
            assert not slider.editing
            assert slider.value == 1.235
            assert app.current_view == "settings"

            # 超出范围的值按边界收口；空输入回车保持原值
            await pilot.press("enter")
            await pilot.press("5")
            await pilot.press("enter")
            await pilot.pause()
            assert slider.value == 2.0

            await pilot.press("enter")
            await pilot.press("backspace", "backspace", "backspace", "backspace")
            await pilot.press("enter")
            await pilot.pause()
            assert slider.value == 2.0

    _run(scenario)


def test_reader_slider_syncs_with_settings_and_live_service(monkeypatch):
    import butler.tui.mixins.events as events_mod
    from butler.tui.content_panels import ReaderPanel
    from butler.tui.main import ButlerTUI
    from butler.tui.widgets import RateSlider

    saved: list[float] = []
    monkeypatch.setattr(events_mod, "save_default_rate", lambda v: (saved.append(v), v)[1])

    class FakeService:
        def __init__(self):
            self.calls = []

        def set_rate(self, rate, persist=True):
            self.calls.append((rate, persist))
            return rate

        def status(self):
            return {"open": False}

    async def scenario():
        app = ButlerTUI()
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            app._handle_slash_command("/view 设置")
            await pilot.pause()
            app.query_one("#view-settings Tabs").active = "tab-voice"
            await pilot.pause()
            await pilot.pause()
            settings_slider = app.query_one("#settings-rate", RateSlider)
            settings_slider.set_value(1.3)
            await pilot.pause()
            assert saved[-1] == 1.3
            assert "1.300x" in settings_slider.render().plain

            # 切到朗读面板：滑块同步到 1.300x，键盘焦点在语速条上
            app._handle_slash_command("/view 朗读")
            await pilot.pause()
            panel = app.query_one("#view-reader", ReaderPanel)
            reader_slider = app.query_one("#reader-rate", RateSlider)
            assert reader_slider.value == 1.3
            assert app.focused is reader_slider
            assert "语速" in reader_slider.render().plain

            # 接上朗读服务：在朗读面板里调语速，服务从下一段起换速，设置页滑块跟着变
            fake = FakeService()
            panel._service = fake
            await pilot.press("left")
            await pilot.pause()
            assert reader_slider.value == 1.295
            assert fake.calls[-1] == (1.295, False)
            assert settings_slider.value == 1.295
            assert saved[-1] == 1.295

            # esc 回对话后焦点还给输入框，打字有反应
            await pilot.press("escape")
            await pilot.pause()
            assert app.current_view == "chat"
            assert app.focused is app.query_one("#chat-input")
            await pilot.press("a")
            await pilot.pause()
            assert app.query_one("#chat-input").value == "a"

    _run(scenario)


def test_reader_panel_faces_render_without_shadowing_textual_hook():
    """ReaderPanel 自己那个画正文的方法不能叫 _render（会顶掉 Textual 的渲染钩子）。"""

    from textual.widget import Widget

    from butler.tui.content_panels import ReaderPanel

    assert "_render" not in ReaderPanel.__dict__
    assert ReaderPanel._render is Widget._render
