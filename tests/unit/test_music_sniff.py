"""文件头嗅探：后缀能撒谎，文件头不能。

酷狗 / 网易云下载出来的加密文件经常被手动改成 .flac，只认后缀会把它们判成「能播」，
然后播放器一声不响地失败——用户以为是播放器坏了，跑去装解码器，越走越远。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from butler.core.music.tags import (  # noqa: E402
    file_status,
    renamed_from_protected,
    sniff_container,
)


def _w(path: Path, head: bytes, size: int = 4096) -> Path:
    path.write_bytes(head + b"\x00" * max(0, size - len(head)))
    return path


def test_real_flac_is_playable(tmp_path):
    f = _w(tmp_path / "a.flac", b"fLaC\x00\x00\x00\x22")
    assert sniff_container(f) == "flac"
    assert file_status(f) == "playable"


def test_encrypted_blob_named_flac_is_not_playable(tmp_path):
    """真实场景：kgg 密文被改成 .flac。头部是随机字节，认不出任何容器。"""
    f = _w(tmp_path / "歌.kgg.flac", bytes.fromhex("7cd532eb8602 7f4b".replace(" ", "")))
    assert sniff_container(f) is None
    assert file_status(f) == "unknown"


def test_unknown_magic_beats_lying_extension(tmp_path):
    """后缀 .mp3 但内容是密文，同样不能判成能播。"""
    f = _w(tmp_path / "b.mp3", bytes(range(16)))
    assert file_status(f) == "unknown"


@pytest.mark.parametrize(
    ("head", "kind", "status"),
    [
        (b"ID3\x04\x00\x00\x00", "mp3", "playable"),
        (b"\xff\xfb\x90\x64", "mp3", "playable"),
        (b"OggS\x00\x02\x00\x00", "ogg", "playable"),
        (b"RIFF\x24\x08\x00\x00WAVEfmt ", "wav", "playable"),
        (b"\x00\x00\x00\x20ftypM4A ", "mp4", "playable"),
        (b"MAC \x96\x0f\x00\x00", "ape", "transcode"),
        (b"DSD \x1c\x00\x00\x00", "dsf", "transcode"),
        (b"FRM8\x00\x00\x00\x00", "dff", "transcode"),
        (b"FORM\x00\x00\x00\x00AIFF", "aiff", "transcode"),
        (b"\x30\x26\xb2\x75\x8e\x66\xcf\x11", "wma", "transcode"),
        (b"CTENFDAM\x01\x70", "ncm", "protected"),
    ],
)
def test_magic_table(tmp_path, head, kind, status):
    f = _w(tmp_path / "probe.bin", head)
    assert sniff_container(f) == kind
    assert file_status(f) == status


def test_missing_file_falls_back_to_extension():
    """文件还没落盘时（预检、测试），只能信后缀，不能直接判 unknown。"""
    assert file_status("不存在.flac") == "playable"
    assert file_status("不存在.ncm") == "protected"
    assert file_status("不存在.dsf") == "transcode"


def test_tiny_file_is_unknown_not_crash(tmp_path):
    f = tmp_path / "empty.flac"
    f.write_bytes(b"")
    assert sniff_container(f) is None
    assert file_status(f) == "unknown"


def test_renamed_from_protected_reads_all_suffixes(tmp_path):
    assert renamed_from_protected("歌.kgg.flac") == ".kgg"
    assert renamed_from_protected("歌.ncm.mp3") == ".ncm"
    assert renamed_from_protected("歌.qmc0.flac") == ".qmc0"
    assert renamed_from_protected("普通歌.flac") == ""
    assert renamed_from_protected("a.kgg") == ""  # 只有一层，交给扩展名判定
