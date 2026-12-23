"""转码与格式分类：按需转、缓存、无 ffmpeg 时明说。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from butler.core.music import transcode  # noqa: E402
from butler.core.music.tags import (  # noqa: E402
    PROTECTED_EXTENSIONS,
    SCAN_EXTENSIONS,
    TRANSCODE_EXTENSIONS,
    file_status,
)


def test_three_kinds_are_disjoint_and_all_scanned():
    assert not set(PROTECTED_EXTENSIONS) & set(TRANSCODE_EXTENSIONS)
    for ext in PROTECTED_EXTENSIONS + TRANSCODE_EXTENSIONS:
        assert ext in SCAN_EXTENSIONS, f"{ext} 扫不到，用户拖进来会直接消失"


def test_file_status_splits_three_way(tmp_path):
    assert file_status("a.mp3") == "playable"
    assert file_status("a.FLAC") == "playable"
    assert file_status("a.ncm") == "protected"
    assert file_status("a.QMCflac") == "protected"
    assert file_status("a.ape") == "transcode"
    assert file_status("a.dsf") == "transcode"


def test_plan_keeps_lossless_lossless(tmp_path):
    ape = tmp_path / "x.ape"
    ape.write_bytes(b"x")
    plan = transcode.plan_for(ape)
    assert plan.needed and plan.target_ext == ".flac"


def test_plan_downmixes_dsd_with_reason(tmp_path):
    dsf = tmp_path / "x.dsf"
    dsf.write_bytes(b"x")
    plan = transcode.plan_for(dsf)
    assert plan.target_ext == ".flac"
    assert plan.sample_rate == 88200
    assert "降采样" in plan.reason


def test_plan_uses_aac_for_lossy_sources(tmp_path):
    wma = tmp_path / "x.wma"
    wma.write_bytes(b"x")
    plan = transcode.plan_for(wma)
    assert plan.target_ext == ".m4a"


def test_playable_files_are_not_touched(tmp_path):
    mp3 = tmp_path / "x.mp3"
    mp3.write_bytes(b"x")
    assert transcode.plan_for(mp3).needed is False
    assert transcode.ensure_playable(mp3) == mp3


def test_cache_key_changes_when_file_changes(tmp_path):
    f = tmp_path / "x.ape"
    f.write_bytes(b"1")
    os.utime(f, (1_000_000, 1_000_000))
    first = transcode.cache_key(f, ".flac")
    assert transcode.cache_key(f, ".flac") == first
    os.utime(f, (2_000_000, 2_000_000))
    assert transcode.cache_key(f, ".flac") != first


def test_missing_ffmpeg_raises_actionable_error(tmp_path, monkeypatch):
    monkeypatch.setattr(transcode, "find_ffmpeg", lambda: None)
    ape = tmp_path / "x.ape"
    ape.write_bytes(b"x")
    with pytest.raises(transcode.FfmpegMissing) as exc:
        transcode.ensure_playable(ape, cache_dir=tmp_path / "cache")
    assert "ffmpeg" in str(exc.value)


def test_prune_drops_oldest_until_under_budget(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    for index in range(3):
        f = cache / f"{index}.flac"
        f.write_bytes(b"0" * 100)
        os.utime(f, (1_000 + index, 1_000 + index))
    freed = transcode.prune(cache, budget_bytes=150)
    assert freed == 200
    assert [p.name for p in sorted(cache.iterdir())] == ["2.flac"]


def test_cache_usage_counts_files(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "a.flac").write_bytes(b"0" * 10)
    (cache / "b.m4a").write_bytes(b"0" * 5)
    assert transcode.cache_usage(cache) == {"files": 2, "bytes": 15}
