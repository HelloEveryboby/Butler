"""桌面外壳（C）—— 把同一份 ``/ui/music/`` 装进一个独立窗口。

为什么是 pywebview 而不是 Electron/Tauri：
    - Butler 本身是 Python，桌面壳用 Python 写，打包链不用多一套；
    - pywebview 用系统自带的 WebView，体积几 MB，Electron 光运行时就是 150MB；
    - Tauri 要 Rust 工具链 + 各平台签名，等真要发安装包再上（第三期）。

能力边界（写清楚，免得以为「有桌面壳」就什么都有）：
    ✅ 独立窗口、可置顶、关闭即退出、记住上次窗口大小（交给系统）
    ✅ 托盘（需要 pystray + pillow）
    ✅ 全局媒体键（需要 pynput；WebView 里再配合 MediaSession）
    ❌ 不复制播放逻辑：所有播放能力仍在 ``/ui/music/`` 与 ``/api/music`` 里

任何依赖缺失都只降级、不报错：返回 False，由调用方退回浏览器。
"""

from __future__ import annotations

import contextlib
import logging
import threading

logger = logging.getLogger("MusicDesktop")

WINDOW_TITLE = "AURA · Butler 音乐"
WINDOW_SIZE = (1180, 800)


def _make_tray_icon():
    """画一个 32×32 的小唱片当托盘图标；没有 pillow 就返回 None。"""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((2, 2, 62, 62), fill=(18, 18, 22, 255))
    draw.ellipse((4, 4, 60, 60), outline=(200, 169, 106, 255), width=3)
    draw.ellipse((24, 24, 40, 40), fill=(200, 169, 106, 255))
    draw.ellipse((30, 30, 34, 34), fill=(18, 18, 22, 255))
    return image


def _start_tray(window) -> None:
    """托盘：显示/隐藏窗口、播放/暂停、退出。失败就安静地没有托盘。"""
    try:
        import pystray
    except ImportError:
        logger.info("没装 pystray，托盘不可用")
        return
    image = _make_tray_icon()
    if image is None:
        logger.info("没装 pillow，托盘不可用")
        return

    def show(_icon, _item):
        with contextlib.suppress(Exception):  # 窗口可能已经关了
            window.show()
            window.restore()

    def toggle(_icon, _item):
        with contextlib.suppress(Exception):
            window.evaluate_js("window.__aura && window.__aura.toggle()")

    def quit_app(icon, _item):
        icon.stop()
        with contextlib.suppress(Exception):
            window.destroy()

    menu = pystray.Menu(
        pystray.MenuItem("显示窗口", show, default=True),
        pystray.MenuItem("播放 / 暂停", toggle),
        pystray.MenuItem("退出", quit_app),
    )
    icon = pystray.Icon("butler-music", image, WINDOW_TITLE, menu)
    threading.Thread(target=icon.run, name="music-tray", daemon=True).start()


def _start_media_keys(window) -> None:
    """全局媒体键。只在 pynput 装得上时生效，且永远不阻塞主线程。"""
    try:
        from pynput import keyboard
    except ImportError:
        logger.info("没装 pynput，全局媒体键不可用（页面聚焦时仍可用空格/方向键）")
        return

    def call(js: str) -> None:
        with contextlib.suppress(Exception):
            window.evaluate_js(f"window.__aura && {js}")

    def on_press(key):
        name = getattr(key, "name", "")
        if name == "media_play_pause":
            call("__aura.toggle()")
        elif name == "media_next":
            call("__aura.next()")
        elif name == "media_previous":
            call("__aura.prev()")

    listener = keyboard.Listener(on_press=on_press)
    listener.daemon = True
    listener.start()


def open_player(
    url: str,
    title: str = WINDOW_TITLE,
    tray: bool = False,
    size: tuple[int, int] = WINDOW_SIZE,
) -> bool:
    """打开桌面窗口。装不上 pywebview 就返回 False（调用方退浏览器）。"""
    try:
        import webview
    except ImportError:
        logger.warning("没装 pywebview，无法开桌面窗口")
        return False

    window = webview.create_window(
        title,
        url,
        width=size[0],
        height=size[1],
        min_size=(860, 600),
        background_color="#08080A",
        text_select=False,
    )

    def _after_start():
        if tray:
            _start_tray(window)
        _start_media_keys(window)

    try:
        webview.start(_after_start)
    except Exception as exc:  # noqa: BLE001 - GTK/WebKit 缺失时常见
        logger.warning("桌面窗口启动失败：%s", exc)
        return False
    return True
