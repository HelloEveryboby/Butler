"""把浏览器播不了的音频转成能播的 —— 按需转，转完缓存，不动原文件。

为什么是转码而不是解码器：APE / WMA / ALAC / DSD 这些要自己写解码要几万行，
还要跟着格式变体长期维护；ffmpeg 一条命令覆盖几百种，且是 SIMD 优化过的。
这个模块只负责「什么时候转、转成什么、转到哪、什么时候清」。

三条原则：
1. **原文件只读**。转出来的东西一律落在缓存目录，删了随时能重建。
2. **无损源转无损**。APE / AIFF / WV / DSD 这类转 FLAC，不做二次有损压缩。
3. **没 ffmpeg 就明说**。不假装支持，让上层把歌标灰并给一句安装提示。
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

# 编码是明文、但浏览器解不了，需要转码的扩展名
TRANSCODE_EXTENSIONS = (
    ".ape",
    ".wma",
    ".aiff",
    ".aif",
    ".wv",
    ".tak",
    ".tta",
    ".mpc",
    ".dsf",
    ".dff",
)

# 无损源：转 FLAC，不降质
LOSSLESS_SOURCES = {
    ".ape",
    ".aiff",
    ".aif",
    ".wv",
    ".tak",
    ".tta",
    ".dsf",
    ".dff",
}

# DSD 必须先降采样成 PCM，这是格式决定的，不是"不支持"
DSD_SOURCES = {".dsf", ".dff"}
DSD_TARGET_RATE = 88200

FLAC_QUALITY = "5"
AAC_BITRATE = "192k"

DEFAULT_BUDGET_BYTES = 5 * 1024**3


class TranscodeError(RuntimeError):
    """转码失败，message 直接可以展示给用户。"""


class FfmpegMissing(TranscodeError):
    """机器上没有 ffmpeg。"""


@dataclass(frozen=True)
class Plan:
    """一个文件该怎么转。``target_ext`` 为空表示不需要转。"""

    source: Path
    target_ext: str
    sample_rate: int | None
    reason: str

    @property
    def needed(self) -> bool:
        return bool(self.target_ext)


def find_ffmpeg() -> str | None:
    """找 ffmpeg。PATH 里没有就返回 None，不抛异常。"""
    return shutil.which("ffmpeg")


def has_ffmpeg() -> bool:
    return find_ffmpeg() is not None


def plan_for(path: str | os.PathLike[str]) -> Plan:
    """决定这个文件要不要转、转成什么。"""
    src = Path(path)
    ext = src.suffix.lower()
    if ext not in TRANSCODE_EXTENSIONS:
        return Plan(src, "", None, "浏览器可直接播放")
    if ext in DSD_SOURCES:
        return Plan(src, ".flac", DSD_TARGET_RATE, "DSD 需降采样为 PCM，文件会变大")
    if ext in LOSSLESS_SOURCES:
        return Plan(src, ".flac", None, "无损源，转 FLAC 保持音质")
    return Plan(src, ".m4a", None, "有损源，转 AAC 192k 省空间")


def cache_key(path: Path, target_ext: str) -> str:
    """缓存键包含 mtime 和大小：文件一改，旧产物自动失效。"""
    stat = path.stat()
    raw = f"{path.resolve()}|{stat.st_mtime_ns}|{stat.st_size}|{target_ext}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def default_cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")
    return Path(base) / "butler" / "music"


def _build_command(ffmpeg: str, plan: Plan, dest: Path) -> list[str]:
    cmd = [ffmpeg, "-nostdin", "-y", "-v", "error", "-i", str(plan.source), "-map", "0:a:0"]
    if plan.sample_rate:
        cmd += ["-ar", str(plan.sample_rate)]
    if plan.target_ext == ".flac":
        cmd += ["-c:a", "flac", "-compression_level", FLAC_QUALITY]
    else:
        cmd += ["-c:a", "aac", "-b:a", AAC_BITRATE]
    cmd += ["-f", {".flac": "flac", ".m4a": "ipod"}[plan.target_ext], str(dest)]
    return cmd


def ensure_playable(
    path: str | os.PathLike[str],
    cache_dir: str | os.PathLike[str] | None = None,
    budget_bytes: int = DEFAULT_BUDGET_BYTES,
) -> Path:
    """返回一个浏览器能播的路径。需要转就转，已经有缓存就直接给。"""
    plan = plan_for(path)
    if not plan.needed:
        return plan.source

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise FfmpegMissing("没找到 ffmpeg，装好之后 APE / WMA / DSD 才能播放")

    cache = Path(cache_dir) if cache_dir else default_cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    dest = cache / f"{cache_key(plan.source, plan.target_ext)}{plan.target_ext}"
    if dest.exists() and dest.stat().st_size > 0:
        os.utime(dest, None)  # 刷新 LRU 时间
        return dest

    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        proc = subprocess.run(
            _build_command(ffmpeg, plan, tmp),
            capture_output=True,
            timeout=600,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        tmp.unlink(missing_ok=True)
        raise TranscodeError(f"转码失败：{exc}") from exc

    if proc.returncode != 0 or not tmp.exists() or tmp.stat().st_size == 0:
        stderr = (proc.stderr or b"").decode("utf-8", "replace").strip()
        tmp.unlink(missing_ok=True)
        raise TranscodeError(f"转码失败：{stderr[:200] or 'ffmpeg 返回空结果'}")

    tmp.replace(dest)
    prune(cache, budget_bytes)
    return dest


def prune(cache_dir: str | os.PathLike[str], budget_bytes: int = DEFAULT_BUDGET_BYTES) -> int:
    """超出预算就按最久未用的顺序删，返回删掉的字节数。"""
    cache = Path(cache_dir)
    if not cache.exists():
        return 0
    files = [p for p in cache.iterdir() if p.is_file() and p.suffix != ".part"]
    total = sum(p.stat().st_size for p in files)
    if total <= budget_bytes:
        return 0
    freed = 0
    for item in sorted(files, key=lambda p: p.stat().st_mtime):
        if total - freed <= budget_bytes:
            break
        size = item.stat().st_size
        item.unlink(missing_ok=True)
        freed += size
    return freed


def cache_usage(cache_dir: str | os.PathLike[str] | None = None) -> dict[str, int]:
    """给面板用：缓存占了多少、几首歌。"""
    cache = Path(cache_dir) if cache_dir else default_cache_dir()
    if not cache.exists():
        return {"files": 0, "bytes": 0}
    files = [p for p in cache.iterdir() if p.is_file()]
    return {"files": len(files), "bytes": sum(p.stat().st_size for p in files)}
