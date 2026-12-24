"""音频标签与时长读取 —— 不依赖第三方库。

为什么不用 mutagen：Butler 的分发形态是「解压即用 + 离线」，多一个二进制/纯 Python
依赖就多一个装不上的现场。这里只读三个最常见的容器（ID3v2 / FLAC / MP4），
读不到就算了，用文件名兜底，绝不因为一首歌标签坏了就中断整次扫描。

对外只有一个函数：``read_tags(path)``，返回 dict：
    title / artist / album / track_no / year / duration / cover / cover_mime

所有解析函数都以「不抛异常、能读多少算多少」为原则：外层统一包 try/except。
"""

from __future__ import annotations

import logging
import os
import struct
from pathlib import Path

logger = logging.getLogger(__name__)

# 浏览器能直接播的
AUDIO_EXTENSIONS = (".mp3", ".flac", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".wav")

# 加密容器：不是编码问题，转码/解码器都解决不了。单列出来是为了把它们
# 和「格式不支持」分开——前者要用户在平台里重新导出，后者只需要一个 ffmpeg。
PROTECTED_EXTENSIONS = (
    ".ncm",  # 网易云
    ".qmc0",
    ".qmc2",
    ".qmc3",
    ".qmcflac",
    ".qmcogg",
    ".tkm",  # QQ 音乐（旧）
    ".mflac",
    ".mflac0",
    ".mflac1",
    ".mgg",
    ".mgg0",
    ".mgg1",
    ".mggl",  # QQ 音乐（新）
    ".kgm",
    ".kgma",
    ".kgg",
    ".vpr",  # 酷狗
    ".kwm",  # 酷我
    ".xm",  # 虾米
    ".bkcmp3",
    ".bkcflac",  # Moo
    ".mg3d",  # 咪咕
    ".x2m",
    ".x3m",  # 喜马拉雅
)

# 明文但浏览器解不了，交给 ffmpeg 转（见 transcode.py）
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

# 扫描时要收进来的全部后缀：三类都要收，否则用户拖进来的歌直接消失，
# 那比"报个错"更让人困惑。
SCAN_EXTENSIONS = AUDIO_EXTENSIONS + TRANSCODE_EXTENSIONS + PROTECTED_EXTENSIONS

PROTECTED_HINT = "这是平台加密文件（如网易云 ncm / QQ 音乐 qmc），需在客户端内导出为通用格式"

# 后缀说能播、文件头却不认识：最常见的两种情况是「加密文件被手动改了扩展名」和「下载没下完」。
# 这两句提示的价值在于把用户从「去装解码器」这条错路上拽回来。
UNKNOWN_HINT = (
    "这个文件的扩展名不代表它的真实格式（读文件头没认出音频）："
    "多半是加密文件被改了后缀，也可能是下载不完整。"
    "前者请回原客户端内导出为通用格式，后者重新下载即可。"
)

MIME_BY_EXT = {
    ".mp3": "audio/mpeg",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
    ".wav": "audio/wav",
}


def guess_mime(path: str | os.PathLike[str]) -> str:
    return MIME_BY_EXT.get(Path(path).suffix.lower(), "application/octet-stream")


def read_tags(path: str | os.PathLike[str]) -> dict:
    """读一首歌的标签。永远返回 dict，读不到就是空字段。"""
    result: dict = {
        "title": "",
        "artist": "",
        "album": "",
        "track_no": 0,
        "year": "",
        "duration": 0.0,
        "cover": b"",
        "cover_mime": "",
    }
    p = Path(path)
    suffix = p.suffix.lower()
    try:
        with open(p, "rb") as fh:
            head = fh.read(12)
            fh.seek(0)
            if head[:3] == b"ID3":
                _read_id3(fh, result)
                if suffix == ".mp3":
                    result["duration"] = result["duration"] or _mp3_duration(fh, p.stat().st_size)
            elif head[:4] == b"fLaC":
                _read_flac(fh, result)
            elif suffix in (".m4a", ".aac") or head[4:8] == b"ftyp":
                _read_mp4(fh, result)
            elif suffix == ".wav" or head[:4] == b"RIFF":
                _read_wav(fh, result)
            if suffix == ".mp3" and not result["duration"]:
                result["duration"] = _mp3_duration(fh, p.stat().st_size)
    except (OSError, struct.error, ValueError, IndexError) as exc:
        logger.debug("音频标签解析失败，仅用文件名兜底: %s", exc)
    if not result["title"]:
        result["title"] = _title_from_filename(p)
    return result


def _title_from_filename(path: Path) -> str:
    stem = path.stem
    for sep in (" - ", " – ", "-"):
        if sep in stem:
            left, _, right = stem.partition(sep)
            if left.strip() and right.strip():
                return right.strip() if len(left) <= 40 else stem
    return stem


# --------------------------------------------------------------------------- ID3v2


def _syncsafe(data: bytes) -> int:
    value = 0
    for byte in data:
        value = (value << 7) | (byte & 0x7F)
    return value


def _decode_text(encoding: int, data: bytes) -> str:
    try:
        if encoding == 0:
            text = data.decode("latin-1", "ignore")
        elif encoding == 1:
            text = data.decode("utf-16", "ignore")
        elif encoding == 2:
            text = data.decode("utf-16-be", "ignore")
        else:
            text = data.decode("utf-8", "ignore")
    except (UnicodeDecodeError, LookupError):
        text = data.decode("latin-1", "ignore")
    return text.replace("\x00", "").strip()


def _read_id3(fh, result: dict) -> None:
    header = fh.read(10)
    if len(header) < 10:
        return
    major = header[3]
    flags = header[5]
    size = _syncsafe(header[6:10])
    body = fh.read(size)
    if flags & 0x80:  # unsynchronisation
        body = body.replace(b"\xff\x00", b"\xff")
    offset = 0
    if flags & 0x40 and len(body) > 4:  # extended header
        offset = _syncsafe(body[0:4]) if major == 4 else struct.unpack(">I", body[0:4])[0] + 4
    while offset + 6 < len(body):
        raw_id = body[offset : offset + 4] if major >= 3 else body[offset : offset + 3]
        if not raw_id.strip(b"\x00"):
            break
        if major >= 3:
            frame_id = body[offset : offset + 4].decode("latin-1")
            if major == 4:
                frame_size = _syncsafe(body[offset + 4 : offset + 8])
                frame_flags = body[offset + 8 : offset + 10]
                header_len = 10
            else:
                frame_size = struct.unpack(">I", body[offset + 4 : offset + 8])[0]
                frame_flags = body[offset + 8 : offset + 10]
                header_len = 10
        else:
            frame_id = body[offset : offset + 3].decode("latin-1")
            frame_size = int.from_bytes(body[offset + 3 : offset + 6], "big")
            frame_flags = b""
            header_len = 6
        if frame_size <= 0 or offset + header_len + frame_size > len(body):
            break
        payload = body[offset + header_len : offset + header_len + frame_size]
        offset += header_len + frame_size
        if not payload:
            continue
        if major == 4 and frame_flags and frame_flags[1] & 0x01:  # data length indicator
            payload = payload[4:]
        if major == 4 and frame_flags and frame_flags[1] & 0x02:  # unsync on frame
            payload = payload.replace(b"\xff\x00", b"\xff")
        try:
            _apply_id3_frame(frame_id, payload, result)
        except (IndexError, struct.error, ValueError):
            continue


_TEXT_FRAMES = {
    "TIT2": "title",
    "TT2": "title",
    "TPE1": "artist",
    "TP1": "artist",
    "TALB": "album",
    "TAL": "album",
    "TYER": "year",
    "TYE": "year",
    "TDRC": "year",
    "TRCK": "track_no",
    "TRK": "track_no",
}


def _apply_id3_frame(frame_id: str, payload: bytes, result: dict) -> None:
    field = _TEXT_FRAMES.get(frame_id)
    if field:
        text = _decode_text(payload[0], payload[1:])
        if field == "track_no":
            digits = "".join(ch for ch in text.split("/")[0] if ch.isdigit())
            result["track_no"] = int(digits) if digits else 0
        elif field == "year":
            result["year"] = text[:4] if text else ""
        elif not result.get(field):
            result[field] = text
        return
    if frame_id in ("APIC", "PIC"):
        _parse_apic(payload, result, legacy=frame_id == "PIC")


def _parse_apic(payload: bytes, result: dict, legacy: bool = False) -> None:
    if result.get("cover"):
        return
    encoding = payload[0]
    pos = 1
    if legacy:  # v2.2: 3 字节图片格式，如 JPG/PNG
        fmt = payload[pos : pos + 3].decode("latin-1", "ignore").upper()
        mime = "image/jpeg" if fmt in ("JPG", "JPEG") else f"image/{fmt.lower() or 'jpeg'}"
        pos += 3
    else:
        end = payload.find(b"\x00", pos)
        if end < 0:
            return
        mime = payload[pos:end].decode("latin-1", "ignore") or "image/jpeg"
        pos = end + 1
    pos += 1  # picture type
    if encoding in (1, 2):
        # 描述是 UTF-16，找双字节空终止
        while pos + 1 < len(payload) and payload[pos : pos + 2] != b"\x00\x00":
            pos += 2
        pos += 2
    else:
        end = payload.find(b"\x00", pos)
        if end < 0:
            return
        pos = end + 1
    data = payload[pos:]
    if len(data) > 64:
        result["cover"] = data
        result["cover_mime"] = mime if mime.startswith("image/") else "image/jpeg"


# ----------------------------------------------------------------------------- MP3


_BITRATES_V1_L3 = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0]
_BITRATES_V2_L3 = [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0]
_SAMPLE_RATES = {3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000]}


def _mp3_duration(fh, file_size: int) -> float:
    """先找 Xing/Info 帧里的总帧数，找不到就按首帧比特率估算 CBR。"""
    fh.seek(0)
    head = fh.read(10)
    start = 0
    if head[:3] == b"ID3" and len(head) >= 10:
        start = 10 + _syncsafe(head[6:10])
    fh.seek(start)
    chunk = fh.read(min(64 * 1024, max(0, file_size - start)))
    pos = 0
    while pos + 4 < len(chunk):
        if chunk[pos] != 0xFF or (chunk[pos + 1] & 0xE0) != 0xE0:
            pos += 1
            continue
        b1, b2, b3 = chunk[pos + 1], chunk[pos + 2], chunk[pos + 3]
        version_bits = (b1 >> 3) & 0x03
        layer_bits = (b1 >> 1) & 0x03
        bitrate_index = (b2 >> 4) & 0x0F
        rate_index = (b2 >> 2) & 0x03
        if version_bits == 1 or layer_bits == 0 or bitrate_index in (0, 15) or rate_index == 3:
            pos += 1
            continue
        table = _BITRATES_V1_L3 if version_bits == 3 else _BITRATES_V2_L3
        bitrate = table[bitrate_index] * 1000
        sample_rate = _SAMPLE_RATES[version_bits][rate_index]
        if not bitrate or not sample_rate:
            pos += 1
            continue
        samples_per_frame = 1152 if version_bits == 3 else 576
        # side info 长度决定 Xing 位置
        mono = (b3 >> 6) == 3
        side = (32 if mono else 17) if version_bits == 3 else (17 if mono else 9)
        xing_at = pos + 4 + side
        if chunk[xing_at : xing_at + 4] in (b"Xing", b"Info"):
            flags = int.from_bytes(chunk[xing_at + 4 : xing_at + 8], "big")
            if flags & 0x0001:
                frames = int.from_bytes(chunk[xing_at + 8 : xing_at + 12], "big")
                if frames:
                    return round(frames * samples_per_frame / sample_rate, 2)
        audio_bytes = max(0, file_size - start - pos)
        return round(audio_bytes * 8 / bitrate, 2)
    return 0.0


# ---------------------------------------------------------------------------- FLAC


def _read_flac(fh, result: dict) -> None:
    fh.seek(4)
    while True:
        header = fh.read(4)
        if len(header) < 4:
            return
        block_type = header[0] & 0x7F
        last = bool(header[0] & 0x80)
        length = int.from_bytes(header[1:4], "big")
        if length > 16 * 1024 * 1024:
            return
        data = fh.read(length)
        if block_type == 0 and len(data) >= 18:
            packed = int.from_bytes(data[10:18], "big")
            sample_rate = (packed >> 44) & 0xFFFFF
            total_samples = packed & ((1 << 36) - 1)
            if sample_rate and total_samples:
                result["duration"] = round(total_samples / sample_rate, 2)
        elif block_type == 4:
            _parse_vorbis_comment(data, result)
        elif block_type == 6:
            _parse_flac_picture(data, result)
        if last:
            return


def _parse_vorbis_comment(data: bytes, result: dict) -> None:
    pos = 0
    vendor_len = int.from_bytes(data[pos : pos + 4], "little")
    pos += 4 + vendor_len
    count = int.from_bytes(data[pos : pos + 4], "little")
    pos += 4
    mapping = {
        "TITLE": "title",
        "ARTIST": "artist",
        "ALBUM": "album",
        "DATE": "year",
        "TRACKNUMBER": "track_no",
    }
    for _ in range(min(count, 128)):
        if pos + 4 > len(data):
            return
        size = int.from_bytes(data[pos : pos + 4], "little")
        pos += 4
        entry = data[pos : pos + size]
        pos += size
        text = entry.decode("utf-8", "ignore")
        key, _, value = text.partition("=")
        field = mapping.get(key.upper())
        if not field or not value:
            continue
        if field == "track_no":
            digits = "".join(ch for ch in value.split("/")[0] if ch.isdigit())
            result["track_no"] = int(digits) if digits else 0
        elif field == "year":
            result["year"] = value[:4]
        elif not result.get(field):
            result[field] = value.strip()


def _parse_flac_picture(data: bytes, result: dict) -> None:
    if result.get("cover"):
        return
    pos = 4  # picture type
    mime_len = int.from_bytes(data[pos : pos + 4], "big")
    pos += 4
    mime = data[pos : pos + mime_len].decode("latin-1", "ignore")
    pos += mime_len
    desc_len = int.from_bytes(data[pos : pos + 4], "big")
    pos += 4 + desc_len + 16  # 宽高深色
    data_len = int.from_bytes(data[pos : pos + 4], "big")
    pos += 4
    picture = data[pos : pos + data_len]
    if len(picture) > 64:
        result["cover"] = picture
        result["cover_mime"] = mime or "image/jpeg"


# ----------------------------------------------------------------------------- MP4


def _iter_atoms(fh, start: int, end: int, depth: int = 0):
    """遍历 MP4 box，产出 (类型, 数据起点, 数据终点)。"""
    if depth > 6:
        return
    pos = start
    while pos + 8 <= end:
        fh.seek(pos)
        header = fh.read(8)
        if len(header) < 8:
            return
        size = int.from_bytes(header[0:4], "big")
        kind = header[4:8].decode("latin-1", "ignore")
        header_len = 8
        if size == 1:
            ext = fh.read(8)
            if len(ext) < 8:
                return
            size = int.from_bytes(ext, "big")
            header_len = 16
        elif size == 0:
            size = end - pos
        if size < header_len or pos + size > end:
            return
        yield kind, pos + header_len, pos + size
        pos += size


def _read_mp4(fh, result: dict) -> None:
    fh.seek(0, os.SEEK_END)
    total = fh.tell()
    for kind, start, end in _iter_atoms(fh, 0, total):
        if kind != "moov":
            continue
        for inner, istart, iend in _iter_atoms(fh, start, end, 1):
            if inner == "mvhd":
                fh.seek(istart)
                payload = fh.read(min(32, iend - istart))
                if payload:
                    version = payload[0]
                    if version == 1 and len(payload) >= 32:
                        timescale = int.from_bytes(payload[20:24], "big")
                        duration = int.from_bytes(payload[24:32], "big")
                    elif len(payload) >= 20:
                        timescale = int.from_bytes(payload[12:16], "big")
                        duration = int.from_bytes(payload[16:20], "big")
                    else:
                        timescale = duration = 0
                    if timescale and duration:
                        result["duration"] = round(duration / timescale, 2)
            elif inner == "udta":
                _read_mp4_udta(fh, istart, iend, result)


def _read_mp4_udta(fh, start: int, end: int, result: dict) -> None:
    for kind, istart, iend in _iter_atoms(fh, start, end, 2):
        if kind == "meta":
            istart += 4  # version + flags
        elif kind not in ("ilst",):
            continue
        for tag, tstart, tend in _iter_atoms(fh, istart, iend, 3):
            if tag != "ilst":
                for data_kind, dstart, dend in _iter_atoms(fh, tstart, tend, 4):
                    if data_kind != "data":
                        continue
                    fh.seek(dstart)
                    payload = fh.read(dend - dstart)
                    if len(payload) < 8:
                        continue
                    _apply_mp4_data(tag, payload[8:], result)
                continue
            for item, istart2, iend2 in _iter_atoms(fh, tstart, tend, 4):
                for data_kind, dstart, dend in _iter_atoms(fh, istart2, iend2, 5):
                    if data_kind == "data":
                        fh.seek(dstart)
                        payload = fh.read(dend - dstart)
                        if len(payload) >= 8:
                            _apply_mp4_data(item, payload[8:], result)


def _apply_mp4_data(tag: str, payload: bytes, result: dict) -> None:
    field_map = {
        "\xa9nam": "title",
        "\xa9ART": "artist",
        "\xa9alb": "album",
        "\xa9day": "year",
        "trkn": "track_no",
    }
    if tag == "covr":
        if not result.get("cover") and len(payload) > 64:
            result["cover"] = payload
            result["cover_mime"] = (
                "image/png" if payload[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
            )
        return
    field = field_map.get(tag)
    if not field or result.get(field) and field != "track_no":
        return
    if field == "track_no":
        result["track_no"] = int.from_bytes(payload[2:4], "big") if len(payload) >= 4 else 0
    else:
        text = payload.decode("utf-8", "ignore").strip("\x00").strip()
        result[field] = text[:4] if field == "year" else text


# ----------------------------------------------------------------------------- WAV


def _read_wav(fh, result: dict) -> None:
    fh.seek(12)
    byte_rate = 0
    data_size = 0
    for kind, start, end in _iter_atoms(fh, 12, os.fstat(fh.fileno()).st_size):
        if kind == "fmt ":
            fh.seek(start)
            payload = fh.read(min(16, end - start))
            if len(payload) >= 12:
                byte_rate = int.from_bytes(payload[8:12], "little")
        elif kind == "data":
            data_size = end - start
    if byte_rate and data_size:
        result["duration"] = round(data_size / byte_rate, 2)


_MAGIC_BYTES = (
    (b"fLaC", "flac"),
    (b"OggS", "ogg"),
    (b"MAC ", "ape"),
    (b"DSD ", "dsf"),
    (b"FRM8", "dff"),
    (b"ID3", "mp3"),
    (b"\x30\x26\xb2\x75\x8e\x66\xcf\x11", "wma"),
    (b"CTENFDAM", "ncm"),
)

_KIND_STATUS = {
    "flac": "playable",
    "mp3": "playable",
    "ogg": "playable",
    "wav": "playable",
    "mp4": "playable",
    "ape": "transcode",
    "dsf": "transcode",
    "dff": "transcode",
    "aiff": "transcode",
    "wma": "transcode",
    "ncm": "protected",
}


def sniff_container(path: str | os.PathLike[str]) -> str | None:
    """只认文件头，不认后缀。认不出返回 None（可能是加密文件改了名）。

    为什么必须看内容：酷狗/网易云下载的加密文件常被人手动改成 ``.flac``，
    光看后缀会判成「能播」，然后播放器一声不响地失败——比直接说「加密的」更糟。
    """
    with open(path, "rb") as fh:
        head = fh.read(12)
    if len(head) < 4:
        return None
    for magic, kind in _MAGIC_BYTES:
        if head.startswith(magic):
            return kind
    if head[0] == 0xFF and (head[1] & 0xE0) == 0xE0:
        return "mp3"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head[4:8] == b"ftyp":
        return "mp4"
    if head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
        return "aiff"
    return None


def _status_by_ext(ext: str) -> str:
    if ext in PROTECTED_EXTENSIONS:
        return "protected"
    if ext in TRANSCODE_EXTENSIONS:
        return "transcode"
    return "playable"


def renamed_from_protected(path: str | os.PathLike[str]) -> str:
    """``歌曲.kgg.flac`` 这种双后缀，返回被改名前的那层后缀（``.kgg``），否则空串。

    用来把提示说得更准：「这个文件原来叫 .kgg」比「格式损坏」有用得多。
    """
    suffixes = Path(path).suffixes
    for suffix in suffixes[:-1]:
        if suffix.lower() in PROTECTED_EXTENSIONS:
            return suffix.lower()
    return ""


def file_status(path: str | os.PathLike[str]) -> str:
    """``playable`` 直出 / ``transcode`` 需转码 / ``protected`` 加密 / ``unknown`` 认不出。

    四种状态对应四种完全不同的处置，混成一个「不支持」会让用户去装解码器。
    后缀先给一个初判，再用文件头确认：后缀能撒谎，文件头不能。
    """
    ext = Path(path).suffix.lower()
    if ext in PROTECTED_EXTENSIONS:
        return "protected"
    try:
        kind = sniff_container(path)
    except OSError:
        # 文件不在（或没权限）时只能信后缀，调用方自己会处理缺失
        return _status_by_ext(ext)
    if kind is None:
        return "unknown"
    return _KIND_STATUS.get(kind, "unknown")
