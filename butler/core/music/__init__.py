"""Butler 音乐内核 —— 一套内核，两个外壳（面板第七屏 / 桌面窗口）。

用法：
    from butler.core.music import music_service

    music_service.library.tracks()      # 曲库
    music_service.start_scan()          # 后台扫描
"""

from __future__ import annotations

import logging
import threading

from butler.core.constants import DATA_DIR
from butler.core.music.library import MusicLibrary, default_music_dir
from butler.core.music.tags import PROTECTED_EXTENSIONS, PROTECTED_HINT
from butler.core.music.transcode import TRANSCODE_EXTENSIONS, cache_usage, has_ffmpeg

logger = logging.getLogger("Music")


class MusicService:
    def __init__(self, data_dir=None):
        self.library = MusicLibrary(data_dir or (DATA_DIR / "music"))
        self._thread: threading.Thread | None = None
        self._ensure_default_folder()

    def _ensure_default_folder(self) -> None:
        """第一次用：如果 ~/Music 存在且还没配过，就替用户先选上，省一步。"""
        if self.library.folders():
            return
        candidate = default_music_dir()
        if candidate.is_dir():
            self.library.set_folders([str(candidate)])
            logger.info("音乐目录首次初始化：%s", candidate)

    # ------------------------------------------------------------------ 扫描

    def start_scan(self, full: bool = False, folders: list[str] | None = None) -> bool:
        """后台扫描，立即返回。已有一轮在跑就直接拒绝，不排长队。"""
        if self.library.scanning or (self._thread and self._thread.is_alive()):
            return False

        def _run() -> None:
            try:
                stats = self.library.scan(folders=folders, full=full)
                logger.info("音乐扫描完成：%s", stats)
            except Exception as exc:  # noqa: BLE001 - 扫描失败不能拖垮网关
                logger.warning("音乐扫描失败：%s", exc)

        self._thread = threading.Thread(target=_run, name="music-scan", daemon=True)
        self._thread.start()
        return True

    def wait(self, timeout: float = 300.0) -> None:
        if self._thread:
            self._thread.join(timeout)

    def status(self) -> dict:
        data = self.library.status()
        # supported 只列「浏览器直出」的；能转码的和加密的分开说，否则用户
        # 看到一长串以为全都能播，拖进一个 ncm 又播不了。
        data["supported"] = "mp3 / flac / m4a / aac / ogg / opus / wav"
        data["transcode"] = {
            "available": has_ffmpeg(),
            "formats": " / ".join(ext.lstrip(".") for ext in TRANSCODE_EXTENSIONS),
            "targets": "无损源 → flac；有损源 → aac 192k；dsd 降采样到 88.2kHz",
        }
        data["protected"] = {
            "formats": " / ".join(ext.lstrip(".") for ext in PROTECTED_EXTENSIONS),
            "hint": PROTECTED_HINT,
        }
        data["transcode_cache"] = cache_usage()
        return data


music_service = MusicService()
