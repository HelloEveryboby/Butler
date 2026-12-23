"""``/api/music/*`` —— 音乐内核的 HTTP 层，面板第七屏与桌面窗口共用。

认证：网关其余接口走 ``Authorization: Bearer``；但 ``<audio src>`` 和 ``<img src>``
发不了自定义头，所以这里额外接受 ``?token=``。这是本地工具，令牌本来就存在本机
``data/api_token``（0600），把它放进 URL 的代价是可能出现在本机日志里，
换来的是「播放器不用自己做代理」。什么该换什么不该换，写在这里免得以后误以为漏了。
"""

from __future__ import annotations

import hmac
import logging
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.middleware.base import BaseHTTPMiddleware

from butler.core.music import music_service
from butler.core.music.stream import RangeNotSatisfiable, iter_file, parse_range
from butler.core.music.tags import (
    PROTECTED_HINT,
    UNKNOWN_HINT,
    file_status,
    guess_mime,
)
from butler.core.music.transcode import FfmpegMissing, TranscodeError, ensure_playable

logger = logging.getLogger("MusicAPI")

# 播放器界面的挂载路径：CLI 拼地址、面板建 iframe 都从这里取，避免两处各写一遍
UI_PATH = "/ui/music/"

router = APIRouter(prefix="/api/music", tags=["music"])


def _expected_token() -> str:
    try:
        from butler.core.api_token import read_api_token

        return read_api_token() or ""
    except Exception:  # noqa: BLE001
        return ""


def require_token(request: Request) -> None:
    """头部 Bearer 或 ``?token=``，两种都认。"""
    token = request.query_params.get("token", "")
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        token = header[7:].strip()
    expected = _expected_token()
    if not expected:
        raise HTTPException(status_code=503, detail="网关令牌未配置")
    if not token or not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="令牌不对")


class MusicCorsMiddleware(BaseHTTPMiddleware):
    """只对 ``/api/music/*`` 放开跨域。

    为什么要开这个口子：离线单文件版（``file://`` 打开）也可以连回本机网关当客户端用，
    而 ``file://`` 的 Origin 是字面量 ``null``，不加头浏览器会拦掉 fetch。

    边界：只覆盖音乐路径；鉴权仍是 ``?token=``（43 位随机串，存在 0600 的 data/api_token），
    不带 Cookie，所以按 Origin 回显即可，不开 ``allow_credentials``。
    也就是说：本机别的网页即使能发请求，没有令牌照样读不到你的曲库。
    """

    async def dispatch(self, request: Request, call_next):
        if not request.url.path.startswith("/api/music"):
            return await call_next(request)
        if request.method == "OPTIONS":
            response: Response = Response(status_code=204)
        else:
            response = await call_next(request)
        origin = request.headers.get("origin")
        if origin:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
            response.headers["Access-Control-Allow-Headers"] = "*"
            response.headers["Access-Control-Max-Age"] = "600"
        return response


def _ok(payload: dict | None = None) -> JSONResponse:
    body = {"success": True}
    if payload:
        body.update(payload)
    return JSONResponse(body)


# --------------------------------------------------------------------- 状态/配置


@router.get("/status", dependencies=[Depends(require_token)])
def music_status() -> JSONResponse:
    # ui_path 给前端拼 iframe 用：挂载点只有一处真相，这里不含令牌
    return _ok({"status": {**music_service.status(), "ui_path": UI_PATH}})


@router.post("/folders", dependencies=[Depends(require_token)])
async def music_folders(request: Request) -> JSONResponse:
    payload = await request.json()
    action = str(payload.get("action") or "add")
    path = str(payload.get("path") or "").strip()
    library = music_service.library
    if action == "set":
        folders = library.set_folders(payload.get("folders") or [])
    elif action == "remove":
        folders = library.remove_folder(path)
    else:
        if not path:
            raise HTTPException(status_code=400, detail="缺少目录路径")
        if not Path(path).expanduser().is_dir():
            raise HTTPException(status_code=400, detail=f"目录不存在：{path}")
        folders = library.add_folder(path)
    return _ok({"folders": folders})


@router.post("/scan", dependencies=[Depends(require_token)])
async def music_scan(request: Request) -> JSONResponse:
    payload = {}
    try:
        payload = await request.json()
    except ValueError:
        payload = {}
    full = bool(payload.get("full", False))
    folders = payload.get("folders") or None
    started = music_service.start_scan(full=full, folders=folders)
    return _ok({"started": started, "scanning": music_service.library.scanning})


# ------------------------------------------------------------------------- 曲库


@router.get("/tracks", dependencies=[Depends(require_token)])
def music_tracks(
    q: str = "",
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
    sort: str = "artist",
    album: str = "",
) -> JSONResponse:
    library = music_service.library
    items = library.tracks(query=q, limit=limit, offset=offset, sort=sort, album=album or None)
    return _ok({"items": items, "total": library.count()})


@router.get("/albums", dependencies=[Depends(require_token)])
def music_albums() -> JSONResponse:
    return _ok({"items": music_service.library.albums()})


@router.get("/recent", dependencies=[Depends(require_token)])
def music_recent(limit: int = Query(20, ge=1, le=100)) -> JSONResponse:
    return _ok({"items": music_service.library.recent(limit)})


@router.post("/play", dependencies=[Depends(require_token)])
async def music_play(request: Request) -> JSONResponse:
    payload = await request.json()
    track_id = int(payload.get("track_id") or 0)
    if not track_id:
        raise HTTPException(status_code=400, detail="缺少 track_id")
    music_service.library.record_play(track_id)
    return _ok()


# ---------------------------------------------------------------- 流 / 封面 / 歌词


@router.get("/stream/{track_id}")
def music_stream(track_id: int, request: Request) -> Response:
    require_token(request)
    library = music_service.library
    track = library.track(track_id)
    if not track:
        raise HTTPException(status_code=404, detail="曲目不存在")
    path = Path(track["path"])
    if not path.exists():
        raise HTTPException(status_code=410, detail="文件已被移动或删除")
    status = track.get("status") or file_status(path)
    if status == "protected":
        # 415 而不是 404：文件在、只是加密。告诉用户该去哪儿导，别让他以为文件坏了
        raise HTTPException(status_code=415, detail=PROTECTED_HINT)
    if status == "unknown":
        raise HTTPException(status_code=415, detail=UNKNOWN_HINT)
    if status == "transcode":
        try:
            path = ensure_playable(path)
        except FfmpegMissing as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except TranscodeError as exc:
            raise HTTPException(status_code=415, detail=str(exc)) from exc
    size = path.stat().st_size
    mime = guess_mime(path)
    etag = f'"{track_id}-{int(path.stat().st_mtime)}-{size}"'
    # 中文歌名很常见，而 HTTP 头只能是 latin-1：ASCII 兜底 + RFC 5987 的 filename*
    ascii_name = path.name.encode("ascii", "ignore").decode().strip() or f"track{path.suffix}"
    quoted = quote(path.name, safe="")
    headers = {
        "Accept-Ranges": "bytes",
        "ETag": etag,
        "Cache-Control": "private, max-age=0, must-revalidate",
        "Content-Disposition": f"inline; filename=\"{ascii_name}\"; filename*=UTF-8''{quoted}",
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    try:
        span = parse_range(request.headers.get("range"), size)
    except RangeNotSatisfiable as exc:
        return Response(
            status_code=416,
            headers={**headers, "Content-Range": f"bytes */{size}"},
            content=str(exc).encode(),
        )
    if span is None:
        headers["Content-Length"] = str(size)
        return StreamingResponse(iter_file(path), media_type=mime, headers=headers)
    start, end = span
    headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    headers["Content-Length"] = str(end - start + 1)
    return StreamingResponse(
        iter_file(path, start, end), status_code=206, media_type=mime, headers=headers
    )


@router.get("/cover/{track_id}")
def music_cover(track_id: int, request: Request) -> Response:
    require_token(request)
    cover = music_service.library.cover_path(track_id)
    if not cover:
        raise HTTPException(status_code=404, detail="这首没有封面")
    data = cover.read_bytes()
    mime = "image/png" if cover.suffix == ".png" else "image/jpeg"
    return Response(
        content=data,
        media_type=mime,
        headers={"Cache-Control": "private, max-age=604800", "ETag": f'"{cover.name}"'},
    )


@router.get("/lyrics/{track_id}", dependencies=[Depends(require_token)])
def music_lyrics(track_id: int) -> JSONResponse:
    text = music_service.library.lyrics(track_id)
    return _ok({"track_id": track_id, "lyrics": text})


# ---------------------------------------------------------------------- 播放列表


@router.get("/playlists", dependencies=[Depends(require_token)])
def playlists() -> JSONResponse:
    return _ok({"items": music_service.library.playlists()})


@router.post("/playlists", dependencies=[Depends(require_token)])
async def playlist_create(request: Request) -> JSONResponse:
    payload = await request.json()
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="缺少列表名")
    playlist_id = music_service.library.create_playlist(name)
    return _ok({"id": playlist_id})


@router.delete("/playlists/{playlist_id}", dependencies=[Depends(require_token)])
def playlist_delete(playlist_id: int) -> JSONResponse:
    music_service.library.delete_playlist(playlist_id)
    return _ok()


@router.get("/playlists/{playlist_id}/tracks", dependencies=[Depends(require_token)])
def playlist_tracks(playlist_id: int) -> JSONResponse:
    return _ok({"items": music_service.library.playlist_tracks(playlist_id)})


@router.post("/playlists/{playlist_id}/tracks", dependencies=[Depends(require_token)])
async def playlist_add(playlist_id: int, request: Request) -> JSONResponse:
    payload = await request.json()
    track_id = int(payload.get("track_id") or 0)
    if not track_id:
        raise HTTPException(status_code=400, detail="缺少 track_id")
    music_service.library.add_to_playlist(playlist_id, track_id)
    return _ok()


@router.delete("/playlists/{playlist_id}/tracks/{track_id}", dependencies=[Depends(require_token)])
def playlist_remove(playlist_id: int, track_id: int) -> JSONResponse:
    music_service.library.remove_from_playlist(playlist_id, track_id)
    return _ok()
