"""本地曲库 —— SQLite 索引 + 增量扫描。

三条硬规则（写在这里，以后谁改都得先看）：
    1. **只读用户文件**：扫描不移动、不改名、不写标签。删歌只删索引，`missing` 标记而不是删行。
    2. **增量靠 mtime + size**：同一路径这两个值没变就跳过解析，1 万首重扫是秒级。
    3. **单进程单连接**：SQLite 用 ``check_same_thread=False`` + 进程内锁，
       面板、CLI、桌面壳共用同一个 ``music_service``，不各开一份。

数据库放在 ``data/music/library.db``，封面文件放 ``data/music/covers/<sha1>.<ext>``。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from butler.core.music.tags import SCAN_EXTENSIONS, file_status, read_tags

logger = logging.getLogger("MusicLibrary")

_SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT NOT NULL UNIQUE,
    folder TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    artist TEXT NOT NULL DEFAULT '',
    album TEXT NOT NULL DEFAULT '',
    track_no INTEGER NOT NULL DEFAULT 0,
    year TEXT NOT NULL DEFAULT '',
    duration REAL NOT NULL DEFAULT 0,
    size INTEGER NOT NULL DEFAULT 0,
    mtime REAL NOT NULL DEFAULT 0,
    ext TEXT NOT NULL DEFAULT '',
    cover_id TEXT NOT NULL DEFAULT '',
    added_at REAL NOT NULL DEFAULT 0,
    missing INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'playable'
);
CREATE INDEX IF NOT EXISTS idx_tracks_artist ON tracks(artist);
CREATE INDEX IF NOT EXISTS idx_tracks_album ON tracks(album);
CREATE INDEX IF NOT EXISTS idx_tracks_folder ON tracks(folder);

CREATE TABLE IF NOT EXISTS playlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    created_at REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS playlist_items (
    playlist_id INTEGER NOT NULL,
    track_id INTEGER NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (playlist_id, track_id)
);

CREATE TABLE IF NOT EXISTS play_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id INTEGER NOT NULL,
    played_at REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);
"""


def default_music_dir() -> Path:
    """没配置过时的默认目录：``~/Music``，不存在就退回 ``~/音乐``，都没有就不扫。"""
    for name in ("Music", "音乐"):
        candidate = Path.home() / name
        if candidate.is_dir():
            return candidate
    return Path.home() / "Music"


class MusicLibrary:
    def __init__(self, data_dir: str | os.PathLike[str] | None = None):
        root = Path(data_dir) if data_dir else Path("data") / "music"
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.cover_dir = root / "covers"
        self.cover_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = root / "library.db"
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._migrate()
            self._conn.commit()
        self._scanning = False
        self._last_scan: dict[str, Any] = {}

    def _migrate(self) -> None:
        """老库补列：status 是后加的，CREATE IF NOT EXISTS 不会给已有表加列。"""
        cols = {row["name"] for row in self._conn.execute("PRAGMA table_info(tracks)")}
        if "status" not in cols:
            self._conn.execute(
                "ALTER TABLE tracks ADD COLUMN status TEXT NOT NULL DEFAULT 'playable'"
            )

    # ------------------------------------------------------------------ 配置

    def folders(self) -> list[str]:
        raw = self._get_setting("folders", "")
        if raw:
            try:
                items = json.loads(raw)
                if isinstance(items, list):
                    return [str(item) for item in items if str(item).strip()]
            except json.JSONDecodeError:
                logger.warning("music folders 配置不是合法 JSON，已忽略：%s", raw)
        return []

    def set_folders(self, folders: Iterable[str]) -> list[str]:
        cleaned: list[str] = []
        for folder in folders:
            path = Path(str(folder)).expanduser()
            try:
                resolved = str(path.resolve())
            except OSError:
                resolved = str(path)
            if resolved and resolved not in cleaned:
                cleaned.append(resolved)
        self._set_setting("folders", json.dumps(cleaned, ensure_ascii=False))
        return cleaned

    def add_folder(self, folder: str) -> list[str]:
        return self.set_folders([*self.folders(), folder])

    def remove_folder(self, folder: str) -> list[str]:
        target = str(Path(folder).expanduser())
        return self.set_folders([item for item in self.folders() if item != target])

    def _get_setting(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def _set_setting(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
            self._conn.commit()

    # ------------------------------------------------------------------ 扫描

    @property
    def scanning(self) -> bool:
        return self._scanning

    def scan(self, folders: list[str] | None = None, full: bool = False) -> dict[str, Any]:
        """扫一遍目录。``full=False`` 时只处理 mtime/size 变了的文件。"""
        if self._scanning:
            return {"ok": False, "error": "正在扫描中，请稍后再试"}
        targets = [str(Path(f).expanduser()) for f in (folders or self.folders())]
        targets = [f for f in targets if Path(f).is_dir()]
        stats: dict[str, Any] = {
            "ok": True,
            "folders": targets,
            "added": 0,
            "updated": 0,
            "skipped": 0,
            "removed": 0,
            "errors": 0,
            "duration_ms": 0,
        }
        if not targets:
            stats.update({"ok": False, "error": "还没有配置音乐目录"})
            return stats
        started = time.time()
        self._scanning = True
        seen: dict[str, set[str]] = {folder: set() for folder in targets}
        try:
            for folder in targets:
                for path in self._iter_audio(folder):
                    seen[folder].add(str(path))
                    try:
                        action = self._index_file(path, folder)
                    except (OSError, sqlite3.Error, ValueError) as exc:  # noqa: BLE001
                        stats["errors"] += 1
                        logger.warning("索引失败 %s: %s", path, exc)
                        continue
                    if action:
                        stats[action] += 1
            if full:
                stats["removed"] = self._mark_missing(seen)
        finally:
            self._scanning = False
        stats["duration_ms"] = int((time.time() - started) * 1000)
        stats["total"] = self.count()
        self._last_scan = {**stats, "at": time.time()}
        return stats

    @staticmethod
    def _iter_audio(folder: str):
        for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for name in filenames:
                if name.startswith("."):
                    continue
                if Path(name).suffix.lower() in SCAN_EXTENSIONS:
                    yield Path(dirpath) / name

    def _index_file(self, path: Path, folder: str) -> str | None:
        stat = path.stat()
        key = str(path)
        with self._lock:
            row = self._conn.execute(
                "SELECT id, mtime, size, missing FROM tracks WHERE path=?", (key,)
            ).fetchone()
        if (
            row
            and not row["missing"]
            and row["mtime"] == stat.st_mtime
            and row["size"] == stat.st_size
        ):
            return "skipped"
        status = file_status(path)
        if status in ("protected", "unknown"):
            # 加密/认不出的文件读不出标签，也没必要尝试；用文件名占位，让它在列表里可见
            tags = {
                "title": "",
                "artist": "",
                "album": "",
                "track_no": 0,
                "year": "",
                "duration": 0.0,
                "cover": b"",
                "cover_mime": "",
            }
        else:
            tags = read_tags(path)
        cover_id = self._store_cover(tags.get("cover") or b"", tags.get("cover_mime") or "")
        now = time.time()
        with self._lock:
            if row:
                self._conn.execute(
                    "UPDATE tracks SET folder=?, title=?, artist=?, album=?, track_no=?, year=?, "
                    "duration=?, size=?, mtime=?, ext=?, cover_id=?, missing=0, status=? WHERE id=?",
                    (
                        folder,
                        tags["title"] or path.stem,
                        tags["artist"],
                        tags["album"],
                        tags["track_no"],
                        tags["year"],
                        tags["duration"],
                        stat.st_size,
                        stat.st_mtime,
                        path.suffix.lower().lstrip("."),
                        cover_id,
                        status,
                        row["id"],
                    ),
                )
                self._conn.commit()
                return "updated"
            self._conn.execute(
                "INSERT INTO tracks(path, folder, title, artist, album, track_no, year, duration, "
                "size, mtime, ext, cover_id, added_at, missing, status) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,?)",
                (
                    key,
                    folder,
                    tags["title"] or path.stem,
                    tags["artist"],
                    tags["album"],
                    tags["track_no"],
                    tags["year"],
                    tags["duration"],
                    stat.st_size,
                    stat.st_mtime,
                    path.suffix.lower().lstrip("."),
                    cover_id,
                    now,
                    status,
                ),
            )
            self._conn.commit()
        return "added"

    def _store_cover(self, data: bytes, mime: str) -> str:
        if not data:
            return ""
        digest = hashlib.sha1(data).hexdigest()
        ext = ".png" if "png" in mime else ".jpg"
        target = self.cover_dir / f"{digest}{ext}"
        if not target.exists():
            try:
                target.write_bytes(data)
            except OSError as exc:
                logger.warning("写封面失败 %s: %s", target, exc)
                return ""
        return target.name

    def cover_path(self, track_id: int) -> Path | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT cover_id FROM tracks WHERE id=?", (track_id,)
            ).fetchone()
        if not row or not row["cover_id"]:
            return None
        candidate = self.cover_dir / row["cover_id"]
        return candidate if candidate.exists() else None

    def _mark_missing(self, seen: dict[str, set[str]]) -> int:
        removed = 0
        with self._lock:
            for folder in seen:
                rows = self._conn.execute(
                    "SELECT id, path, missing FROM tracks WHERE folder=?", (folder,)
                ).fetchall()
                for row in rows:
                    exists = Path(row["path"]).exists()
                    if exists:
                        continue
                    if not row["missing"]:
                        removed += 1
                    self._conn.execute("UPDATE tracks SET missing=1 WHERE id=?", (row["id"],))
            self._conn.commit()
        return removed

    # ------------------------------------------------------------------ 查询

    def count(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS n FROM tracks WHERE missing=0").fetchone()
        return int(row["n"]) if row else 0

    def tracks(
        self,
        query: str = "",
        limit: int = 500,
        offset: int = 0,
        sort: str = "artist",
        album: str | None = None,
    ) -> list[dict]:
        order = {
            "artist": "artist COLLATE NOCASE, album COLLATE NOCASE, track_no, title",
            "title": "title COLLATE NOCASE",
            "added": "added_at DESC",
            "duration": "duration DESC",
        }.get(sort, "artist COLLATE NOCASE, track_no")
        sql = "SELECT * FROM tracks WHERE missing=0"
        params: list[Any] = []
        if query:
            sql += " AND (title LIKE ? OR artist LIKE ? OR album LIKE ? OR path LIKE ?)"
            like = f"%{query}%"
            params.extend([like, like, like, like])
        if album:
            sql += " AND album = ?"
            params.append(album)
        sql += f" ORDER BY {order} LIMIT ? OFFSET ?"
        params.extend([max(1, min(int(limit), 5000)), max(0, int(offset))])
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._row_to_track(row) for row in rows]

    def track(self, track_id: int) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM tracks WHERE id=?", (track_id,)).fetchone()
        return self._row_to_track(row) if row else None

    @staticmethod
    def _row_to_track(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "title": row["title"],
            "artist": row["artist"],
            "album": row["album"],
            "track_no": row["track_no"],
            "year": row["year"],
            "duration": row["duration"],
            "ext": row["ext"],
            "size": row["size"],
            "path": row["path"],
            "has_cover": bool(row["cover_id"]),
            "status": row["status"],
        }

    def albums(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT album, artist, COUNT(*) AS n FROM tracks WHERE missing=0 AND album<>'' "
                "GROUP BY album, artist ORDER BY album COLLATE NOCASE"
            ).fetchall()
        return [{"album": row["album"], "artist": row["artist"], "count": row["n"]} for row in rows]

    def lyrics(self, track_id: int) -> str:
        track = self.track(track_id)
        if not track:
            return ""
        sidecar = Path(track["path"]).with_suffix(".lrc")
        if sidecar.exists():
            try:
                return sidecar.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                return ""
        return ""

    # -------------------------------------------------------------- 播放列表

    def playlists(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT p.id, p.name, COUNT(i.track_id) AS n FROM playlists p "
                "LEFT JOIN playlist_items i ON i.playlist_id = p.id "
                "GROUP BY p.id ORDER BY p.created_at"
            ).fetchall()
        return [{"id": row["id"], "name": row["name"], "count": row["n"]} for row in rows]

    def create_playlist(self, name: str) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO playlists(name, created_at) VALUES(?, ?)",
                (name.strip() or "新列表", time.time()),
            )
            self._conn.commit()
        return int(cur.lastrowid or 0)

    def delete_playlist(self, playlist_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM playlist_items WHERE playlist_id=?", (playlist_id,))
            self._conn.execute("DELETE FROM playlists WHERE id=?", (playlist_id,))
            self._conn.commit()

    def playlist_tracks(self, playlist_id: int) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT t.* FROM playlist_items i JOIN tracks t ON t.id = i.track_id "
                "WHERE i.playlist_id=? ORDER BY i.position",
                (playlist_id,),
            ).fetchall()
        return [self._row_to_track(row) for row in rows]

    def add_to_playlist(self, playlist_id: int, track_id: int) -> None:
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(position), -1) AS p FROM playlist_items WHERE playlist_id=?",
                (playlist_id,),
            ).fetchone()
            position = int(row["p"]) + 1 if row else 0
            self._conn.execute(
                "INSERT OR REPLACE INTO playlist_items(playlist_id, track_id, position) VALUES(?,?,?)",
                (playlist_id, track_id, position),
            )
            self._conn.commit()

    def remove_from_playlist(self, playlist_id: int, track_id: int) -> None:
        with self._lock:
            self._conn.execute(
                "DELETE FROM playlist_items WHERE playlist_id=? AND track_id=?",
                (playlist_id, track_id),
            )
            self._conn.commit()

    # ------------------------------------------------------------------ 记录

    def record_play(self, track_id: int) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO play_history(track_id, played_at) VALUES(?, ?)",
                (track_id, time.time()),
            )
            self._conn.execute(
                "DELETE FROM play_history WHERE id NOT IN "
                "(SELECT id FROM play_history ORDER BY played_at DESC LIMIT 500)"
            )
            self._conn.commit()

    def recent(self, limit: int = 20) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT t.*, MAX(h.played_at) AS last_played FROM play_history h "
                "JOIN tracks t ON t.id = h.track_id GROUP BY t.id "
                "ORDER BY last_played DESC LIMIT ?",
                (max(1, min(int(limit), 100)),),
            ).fetchall()
        items = []
        for row in rows:
            track = self._row_to_track(row)
            track["last_played"] = row["last_played"]
            items.append(track)
        return items

    def status(self) -> dict:
        return {
            "folders": self.folders(),
            "default_folder": str(default_music_dir()),
            "tracks": self.count(),
            "albums": len(self.albums()),
            "playlists": len(self.playlists()),
            "scanning": self._scanning,
            "last_scan": self._last_scan,
            "db": str(self.db_path),
        }

    def close(self) -> None:
        with self._lock:
            self._conn.close()
