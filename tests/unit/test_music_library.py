"""音乐内核：标签解析、增量扫描、Range 分段、歌单。

这几件事坏了用户立刻能感觉到：封面不显示、重扫一遍要等半分钟、
拖进度条又弹回开头。所以测试直接造字节，不依赖真实音乐文件。
"""

from __future__ import annotations

import struct
import types

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from butler.core.music import library as library_mod
from butler.core.music import router as music_router
from butler.core.music.library import MusicLibrary
from butler.core.music.stream import RangeNotSatisfiable, parse_range
from butler.core.music.tags import guess_mime, read_tags

# --------------------------------------------------------------------------- 造样本


def _syncsafe(value: int) -> bytes:
    return bytes([(value >> 21) & 0x7F, (value >> 14) & 0x7F, (value >> 7) & 0x7F, value & 0x7F])


def _id3_frame(frame_id: str, payload: bytes, version: int = 3) -> bytes:
    size = _syncsafe(len(payload)) if version == 4 else struct.pack(">I", len(payload))
    return frame_id.encode("latin-1") + size + b"\x00\x00" + payload


def make_mp3(
    path, title="夜航", artist="陈婧", album="潮汐", cover=b"\xff\xd8\xff" + b"\x00" * 300
):
    frames = _id3_frame("TIT2", b"\x03" + title.encode("utf-8"))
    frames += _id3_frame("TPE1", b"\x03" + artist.encode("utf-8"))
    frames += _id3_frame("TALB", b"\x03" + album.encode("utf-8"))
    frames += _id3_frame("TRCK", b"\x03" + b"3/10")
    apic = b"\x03" + b"image/jpeg\x00" + b"\x03" + b"\x00" + cover
    frames += _id3_frame("APIC", apic)
    tag = b"ID3\x03\x00\x00" + _syncsafe(len(frames)) + frames
    # 一个合法的 MPEG1 Layer3 帧头（128kbps / 44.1kHz），后面补足 4KB 音频
    frame = bytes([0xFF, 0xFB, 0x90, 0x00]) + b"\x00" * 4092
    path.write_bytes(tag + frame * 8)
    return path


def make_flac(path, title="潮汐", artist="李霄", seconds=3.0, sample_rate=44100):
    total = int(seconds * sample_rate)
    packed = (sample_rate << 44) | (2 << 41) | (15 << 36) | total
    streaminfo = b"\x00" * 10 + packed.to_bytes(8, "big")
    streaminfo = streaminfo.ljust(34, b"\x00")
    vendor = b"butler-test"
    comment = struct.pack("<I", len(vendor)) + vendor
    entries = [b"TITLE=" + title.encode(), b"ARTIST=" + artist.encode()]
    comment += struct.pack("<I", len(entries))
    for entry in entries:
        comment += struct.pack("<I", len(entry)) + entry
    header = b"fLaC"
    header += bytes([0x00]) + len(streaminfo).to_bytes(3, "big") + streaminfo
    header += (
        bytes([0x84]) + len(comment).to_bytes(3, "big") + comment
    )  # last block + VORBIS_COMMENT
    path.write_bytes(header + b"\x00" * 512)
    return path


# ---------------------------------------------------------------------------- 标签


def test_read_mp3_id3(tmp_path):
    path = make_mp3(tmp_path / "a.mp3")
    tags = read_tags(path)
    assert tags["title"] == "夜航"
    assert tags["artist"] == "陈婧"
    assert tags["album"] == "潮汐"
    assert tags["track_no"] == 3
    assert tags["cover"].startswith(b"\xff\xd8\xff")
    assert tags["cover_mime"] == "image/jpeg"
    assert tags["duration"] > 0


def test_read_flac(tmp_path):
    path = make_flac(tmp_path / "b.flac")
    tags = read_tags(path)
    assert tags["title"] == "潮汐"
    assert tags["artist"] == "李霄"
    assert tags["duration"] == pytest.approx(3.0, abs=0.05)


def test_missing_title_falls_back_to_filename(tmp_path):
    path = tmp_path / "周杰伦 - 晴天.mp3"
    path.write_bytes(b"\x00" * 64)
    tags = read_tags(path)
    assert tags["title"] == "晴天"


def test_broken_file_does_not_raise(tmp_path):
    path = tmp_path / "broken.flac"
    path.write_bytes(b"fLaC" + b"\x05\xff\xff\xff")
    tags = read_tags(path)
    assert tags["title"] == "broken"


def test_guess_mime():
    assert guess_mime("a.flac") == "audio/flac"
    assert guess_mime("a.m4a") == "audio/mp4"
    assert guess_mime("a.unknown") == "application/octet-stream"


# ---------------------------------------------------------------------------- Range


def test_parse_range_forms():
    assert parse_range(None, 1000) is None
    assert parse_range("bytes=0-99", 1000) == (0, 99)
    assert parse_range("bytes=100-", 1000) == (100, 999)
    assert parse_range("bytes=-200", 1000) == (800, 999)
    assert parse_range("bytes=0-99999", 1000) == (0, 999)
    assert parse_range("bytes=0-1,5-6", 1000) is None  # 多段退化成整段


def test_parse_range_rejects_out_of_bounds():
    with pytest.raises(RangeNotSatisfiable):
        parse_range("bytes=1000-", 1000)
    with pytest.raises(RangeNotSatisfiable):
        parse_range("bytes=-0", 1000)


# ---------------------------------------------------------------------- 曲库扫描


@pytest.fixture()
def library(tmp_path):
    lib = MusicLibrary(tmp_path / "music")
    yield lib
    lib.close()


def test_scan_and_rescan_is_incremental(tmp_path, library):
    folder = tmp_path / "songs"
    folder.mkdir()
    make_mp3(folder / "one.mp3")
    make_flac(folder / "two.flac")
    library.set_folders([str(folder)])

    first = library.scan()
    assert first["added"] == 2
    assert first["total"] == 2

    second = library.scan()
    assert second["added"] == 0
    assert second["skipped"] == 2

    tracks = library.tracks()
    assert {track["title"] for track in tracks} == {"夜航", "潮汐"}
    assert all(track["has_cover"] is False or track["has_cover"] is True for track in tracks)


def test_scan_marks_missing_but_keeps_row(tmp_path, library):
    folder = tmp_path / "songs"
    folder.mkdir()
    track_path = make_mp3(folder / "gone.mp3")
    library.set_folders([str(folder)])
    library.scan()
    assert library.count() == 1

    track_path.unlink()
    stats = library.scan(full=True)
    assert stats["removed"] == 1
    assert library.count() == 0
    assert library.tracks() == []


def test_search_and_album_grouping(tmp_path, library):
    folder = tmp_path / "songs"
    folder.mkdir()
    make_mp3(folder / "a.mp3", title="夜航", artist="陈婧", album="潮汐")
    make_flac(folder / "b.flac", title="晴天", artist="周杰伦")
    library.set_folders([str(folder)])
    library.scan()

    assert [t["title"] for t in library.tracks(query="夜航")] == ["夜航"]
    assert len(library.tracks(query="周杰伦")) == 1
    albums = library.albums()
    assert albums and albums[0]["album"] == "潮汐"


def test_lyrics_sidecar(tmp_path, library):
    folder = tmp_path / "songs"
    folder.mkdir()
    song = make_mp3(folder / "a.mp3")
    song.with_suffix(".lrc").write_text("[00:01.00]此刻的风停在窗台\n", encoding="utf-8")
    library.set_folders([str(folder)])
    library.scan()
    track = library.tracks()[0]
    assert "此刻的风" in library.lyrics(track["id"])


def test_playlists_roundtrip(tmp_path, library):
    folder = tmp_path / "songs"
    folder.mkdir()
    make_mp3(folder / "a.mp3")
    library.set_folders([str(folder)])
    library.scan()
    track_id = library.tracks()[0]["id"]

    playlist_id = library.create_playlist("写代码")
    library.add_to_playlist(playlist_id, track_id)
    assert [t["id"] for t in library.playlist_tracks(playlist_id)] == [track_id]
    assert library.playlists()[0]["count"] == 1

    library.remove_from_playlist(playlist_id, track_id)
    assert library.playlist_tracks(playlist_id) == []
    library.delete_playlist(playlist_id)
    assert library.playlists() == []


def test_play_history(tmp_path, library):
    folder = tmp_path / "songs"
    folder.mkdir()
    make_mp3(folder / "a.mp3")
    library.set_folders([str(folder)])
    library.scan()
    track_id = library.tracks()[0]["id"]
    library.record_play(track_id)
    recent = library.recent()
    assert recent and recent[0]["id"] == track_id


def test_scan_without_folders_reports_error(tmp_path, library):
    stats = library.scan()
    assert stats["ok"] is False
    assert "目录" in stats["error"]


# ------------------------------------------------------------------------- API 层


@pytest.fixture()
def client(tmp_path, monkeypatch):
    folder = tmp_path / "songs"
    folder.mkdir()
    # 特意用中文文件名：HTTP 头只能是 latin-1，这里曾经 500 过
    make_mp3(folder / "夜航.mp3")
    lib = MusicLibrary(tmp_path / "lib")
    lib.set_folders([str(folder)])
    lib.scan()

    fake = types.SimpleNamespace(
        library=lib,
        start_scan=lambda **kwargs: True,
        status=lambda: lib.status(),
    )
    monkeypatch.setattr(music_router, "music_service", fake)
    monkeypatch.setattr(music_router, "_expected_token", lambda: "secret")

    app = FastAPI()
    app.include_router(music_router.router)
    with TestClient(app) as test_client:
        yield test_client
    lib.close()


def test_api_requires_token(client):
    assert client.get("/api/music/tracks").status_code == 401
    assert client.get("/api/music/tracks?token=wrong").status_code == 401
    assert client.get("/api/music/tracks?token=secret").status_code == 200


def test_api_stream_range(client):
    track_id = client.get("/api/music/tracks?token=secret").json()["items"][0]["id"]
    full = client.get(f"/api/music/stream/{track_id}?token=secret")
    assert full.status_code == 200
    assert full.headers["accept-ranges"] == "bytes"

    part = client.get(
        f"/api/music/stream/{track_id}?token=secret", headers={"Range": "bytes=10-19"}
    )
    assert part.status_code == 206
    assert len(part.content) == 10
    assert part.headers["content-range"].startswith("bytes 10-19/")

    bad = client.get(
        f"/api/music/stream/{track_id}?token=secret", headers={"Range": "bytes=9999999-"}
    )
    assert bad.status_code == 416


def test_api_cover_and_lyrics(client):
    items = client.get("/api/music/tracks?token=secret").json()["items"]
    track_id = items[0]["id"]
    # 样本 mp3 带 APIC，应该有封面
    cover = client.get(f"/api/music/cover/{track_id}?token=secret")
    assert cover.status_code == 200
    assert cover.headers["content-type"].startswith("image/")
    lyrics = client.get(f"/api/music/lyrics/{track_id}?token=secret").json()
    assert lyrics["success"] is True


def test_api_scan_reports_started(client):
    response = client.post("/api/music/scan?token=secret", json={"full": True})
    assert response.status_code == 200
    assert response.json()["started"] is True


def test_api_playlist_crud(client):
    items = client.get("/api/music/tracks?token=secret").json()["items"]
    track_id = items[0]["id"]
    created = client.post("/api/music/playlists?token=secret", json={"name": "跑步"})
    playlist_id = created.json()["id"]
    client.post(
        f"/api/music/playlists/{playlist_id}/tracks?token=secret", json={"track_id": track_id}
    )
    tracks = client.get(f"/api/music/playlists/{playlist_id}/tracks?token=secret").json()["items"]
    assert len(tracks) == 1
    assert client.get("/api/music/playlists?token=secret").json()["items"][0]["count"] == 1


def test_default_music_dir_is_path():
    assert library_mod.default_music_dir().name in ("Music", "音乐")


def test_music_api_allows_offline_page_origin(monkeypatch):
    """离线单文件版（Origin: null）要能连回本机网关，且这口子只开给 /api/music/*。"""
    fake = types.SimpleNamespace(
        library=None,
        start_scan=lambda **kwargs: True,
        status=lambda: {"tracks": 0, "folders": [], "scanning": False},
    )
    monkeypatch.setattr(music_router, "music_service", fake)
    monkeypatch.setattr(music_router, "_expected_token", lambda: "secret")

    app = FastAPI()
    app.include_router(music_router.router)
    app.add_middleware(music_router.MusicCorsMiddleware)

    with TestClient(app) as client:
        preflight = client.options(
            "/api/music/status",
            headers={"Origin": "null", "Access-Control-Request-Method": "GET"},
        )
        assert preflight.status_code == 204
        assert preflight.headers["access-control-allow-origin"] == "null"
        assert "GET" in preflight.headers["access-control-allow-methods"]

        # 401 也带跨域头：否则浏览器只报 CORS 错误，看不出其实是令牌不对
        denied = client.get("/api/music/tracks", headers={"Origin": "null"})
        assert denied.status_code == 401
        assert denied.headers["access-control-allow-origin"] == "null"

        ok = client.get("/api/music/status?token=secret", headers={"Origin": "null"})
        assert ok.status_code == 200
        assert ok.json()["status"]["tracks"] == 0

        # 音乐以外的路径不加这层头，普通网页没法借机访问别的接口
        other = client.get("/nope", headers={"Origin": "null"})
        assert "access-control-allow-origin" not in other.headers


def test_status_exposes_ui_path(client):
    """面板 iframe 的挂载路径由后端给：两处各拼一份 URL，改一处必漏另一处。"""
    data = client.get("/api/music/status?token=secret").json()
    assert data["status"]["ui_path"] == "/ui/music/"


def test_stream_refuses_encrypted_file_masquerading_as_flac(monkeypatch, tmp_path):
    """真实案例：酷狗 .kgg 被改成 .flac。内容不是音频头 → 415 + 说清原因。

    以前只看后缀，这类文件会被判成「能播」，然后播放器静默失败，
    用户以为播放器坏了。415 的意义是「文件在，但里面不是音频」。
    """
    folder = tmp_path / "songs"
    folder.mkdir()
    fake_flac = folder / "星河追梦.kgg.flac"
    fake_flac.write_bytes(bytes.fromhex("7cd532eb86027f4b") + b"\x5a" * 8192)

    lib = MusicLibrary(tmp_path / "lib")
    lib.set_folders([str(folder)])
    lib.scan()

    track = lib.tracks()[0]
    assert track["status"] == "unknown"

    fake = types.SimpleNamespace(
        library=lib, start_scan=lambda **kwargs: True, status=lambda: lib.status()
    )
    monkeypatch.setattr(music_router, "music_service", fake)
    monkeypatch.setattr(music_router, "_expected_token", lambda: "secret")

    app = FastAPI()
    app.include_router(music_router.router)

    with TestClient(app) as client:
        resp = client.get(f"/api/music/stream/{track['id']}?token=secret")
        assert resp.status_code == 415
        detail = resp.json()["detail"]
        assert "扩展名" in detail and "下载" in detail
