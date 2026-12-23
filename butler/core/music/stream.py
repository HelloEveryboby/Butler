"""Range 分段 —— 播放器能不能拖动进度条，全看这里。

浏览器的 ``<audio>`` 想 seek 就会发 ``Range: bytes=start-``；服务端如果不回 206
而是整个文件 200，Chrome 会从头重放，Safari 直接不给拖。所以这个文件虽然短，
但它是「能不能用」的分界线，测试里专门盯着它。

只支持单段（``bytes=a-b`` / ``a-`` / ``-n``）。多段直接退化成整段，
浏览器都能接受——多段请求在本地播放场景里从来不是必需的。
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from pathlib import Path

CHUNK = 64 * 1024

_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


class RangeNotSatisfiable(ValueError):
    """请求的区间落在文件之外。"""


def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """返回闭区间 ``(start, end)``；没带 Range 返回 None。"""
    if not header or size <= 0:
        return None
    raw = header.strip()
    if "," in raw:  # 多段：当没写，返回整份
        return None
    match = _RANGE_RE.match(raw)
    if not match:
        return None
    start_text, end_text = match.group(1), match.group(2)
    if not start_text and not end_text:
        return None
    if not start_text:  # bytes=-500 最后 500 字节
        length = int(end_text)
        if length <= 0:
            raise RangeNotSatisfiable("range 长度为 0")
        start = max(0, size - length)
        end = size - 1
    else:
        start = int(start_text)
        end = int(end_text) if end_text else size - 1
    if start >= size:
        raise RangeNotSatisfiable(f"起点 {start} 超过文件大小 {size}")
    end = min(end, size - 1)
    if end < start:
        raise RangeNotSatisfiable("区间终点小于起点")
    return start, end


def iter_file(
    path: str | os.PathLike[str], start: int = 0, end: int | None = None
) -> Iterator[bytes]:
    """按块读文件，避免把整首歌塞进内存。"""
    total = Path(path).stat().st_size
    last = (total - 1) if end is None else min(end, total - 1)
    with open(path, "rb") as fh:
        fh.seek(start)
        remaining = last - start + 1
        while remaining > 0:
            chunk = fh.read(min(CHUNK, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk
