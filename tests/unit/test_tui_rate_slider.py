"""TUI 语速进度条：设置→语音页签与朗读面板里的滑块都能调、能同步、能落盘。

真挂载 ButlerTUI 用 Textual 的 run_test 跑交互（按键/点击），不比对像素，
只断言「控件在、键鼠有反应、两处滑块同步、Changed 冒到 App」。
落盘函数在这里换成记账替身，避免把仓库里的 config.yaml 改掉。
"""

from __future__ import annotations

import asyncio

import pytest

from butler.core.reading.rate import load_default_rate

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
            assert app.focused is slider

            plain = slider.render().plain
            assert "语速" in plain
            assert "▓" in plain and "░" in plain
            assert f"{slider.value:.2f}x" in plain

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


def test_slider_arrows_click_and_persist(monkeypatch):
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

            # ←/→ 步进 0.05，PgUp/PgDn 跨 0.25，Home/End 到两端
            await pilot.press("right")
            await pilot.pause()
            assert slider.value == 1.05
            assert saved[-1] == 1.05
            assert "1.05" in app.status_message

            await pilot.press("pageup")
            await pilot.pause()
            assert slider.value == 1.3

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
            assert slider.render().plain.count("▓") == slider.track_width
            assert "2.00x" in slider.render().plain

            # 点进度条：最左一格 → 0.50x，最右一格 → 2.00x，中间一格按比例定位
            await pilot.click(slider, offset=(slider.track_start, 0))
            await pilot.pause()
            assert slider.value == 0.5
            await pilot.click(slider, offset=(slider.track_start + slider.track_width - 1, 0))
            await pilot.pause()
            assert slider.value == 2.0
            await pilot.click(slider, offset=(slider.track_start + 7, 0))
            await pilot.pause()
            assert slider.value == 1.2  # 7/15 的位置：0.5 + 7/15×1.5 = 1.2
            assert saved[-1] == 1.2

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

            # 切到朗读面板：滑块同步到 1.30x，键盘焦点在语速条上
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
            assert reader_slider.value == 1.25
            assert fake.calls[-1] == (1.25, False)
            assert settings_slider.value == 1.25
            assert saved[-1] == 1.25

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
