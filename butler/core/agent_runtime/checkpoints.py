"""会话级文件检查点 —— 改动前留底，可整轮撤回。

与 `version_store` 的区别：那边是「保存之后」建版本点、面向单文件的版本面板；
这里是「改动之前」留一份原文，按 **轮次** 记账，所以能回答两个问题：

    - 这一轮我到底改了哪几个文件？（checkpoint list）
    - 这一轮的改动整个退回去（checkpoint rewind）

只记元数据与内容 blob，不依赖 git，也不动用户仓库的 index。
"""

from __future__ import annotations

import contextlib
import hashlib
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from butler.core.constants import DATA_DIR

_SCHEMA = """
CREATE TABLE IF NOT EXISTS edits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT,
    turn INTEGER,
    ts REAL,
    tool TEXT,
    path TEXT,
    before_exists INTEGER DEFAULT 0,
    before_sha TEXT,
    after_sha TEXT,
    undone INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_edits_session ON edits(session_id, turn);
CREATE INDEX IF NOT EXISTS idx_edits_path ON edits(path);
"""


@dataclass(frozen=True)
class EditRecord:
    """一次写类工具调用留下的记账。"""

    id: int
    session_id: str | None
    turn: int | None
    ts: float
    tool: str
    path: str
    before_exists: bool
    before_sha: str | None
    after_sha: str | None
    undone: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "turn": self.turn,
            "tool": self.tool,
            "path": self.path,
            "created": bool(self.before_exists),
            "undone": self.undone,
            "at": time.strftime("%H:%M:%S", time.localtime(self.ts)),
        }


# ── 当前作用域（会话 + 轮次） ──────────────────────────────
#
# 工具在工作线程里跑，threading.local / contextvars 都传不过去，所以用一把锁
# 保护的模块级变量：同一轮的所有工具调用共享同一个值，轮次之间由主循环改写。

_lock = threading.Lock()
_scope: tuple[str | None, int | None] = (None, None)


def set_scope(session_id: str | None, turn: int | None) -> None:
    """由 Agent 主循环在每轮工具执行前调用。"""
    global _scope
    with _lock:
        _scope = (session_id, turn)


def clear_scope() -> None:
    set_scope(None, None)


def current_scope() -> tuple[str | None, int | None]:
    with _lock:
        return _scope


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:32]


class CheckpointStore:
    """改动前快照 + 轮次记账 + 撤回。"""

    def __init__(self, db_path: Path | None = None, blob_dir: Path | None = None) -> None:
        base = Path(db_path).parent if db_path else DATA_DIR / "checkpoints"
        self.db_path = Path(db_path) if db_path else base / "checkpoints.db"
        self.blob_dir = Path(blob_dir) if blob_dir else base / "blobs"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.blob_dir.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    # ── 留底 ────────────────────────────────────────────────

    def _put_blob(self, data: bytes) -> str:
        sha = _digest(data)
        target = self.blob_dir / sha
        if not target.exists():
            target.write_bytes(data)
        return sha

    def _read_blob(self, sha: str | None) -> bytes | None:
        if not sha:
            return None
        target = self.blob_dir / sha
        return target.read_bytes() if target.exists() else None

    def record_before(
        self,
        path: str | Path,
        tool: str,
        session_id: str | None = None,
        turn: int | None = None,
    ) -> int | None:
        """在写盘前记下原文；文件不存在也记一条（撤回时删掉新建文件）。"""
        target = Path(path)
        try:
            exists = target.is_file()
            data = target.read_bytes() if exists else b""
        except OSError:
            return None

        scope_session, scope_turn = current_scope()
        session_id = session_id if session_id is not None else scope_session
        turn = turn if turn is not None else scope_turn
        before_sha = self._put_blob(data) if exists else None

        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO edits (session_id, turn, ts, tool, path, before_exists,"
                " before_sha, after_sha, undone) VALUES (?,?,?,?,?,?,?,?,0)",
                (session_id, turn, time.time(), tool, str(target), int(exists), before_sha, None),
            )
            return int(cur.lastrowid or 0)

    def record_after(self, edit_id: int | None, path: str | Path) -> None:
        """记下改动后的摘要，用于判断文件是否又被外部改过。"""
        if not edit_id:
            return
        try:
            data = Path(path).read_bytes()
        except OSError:
            return
        with self._connect() as conn:
            conn.execute("UPDATE edits SET after_sha=? WHERE id=?", (_digest(data), edit_id))

    # ── 查询 ────────────────────────────────────────────────

    def list_edits(
        self,
        turn: int | None = None,
        session_id: str | None = None,
        limit: int = 200,
    ) -> list[EditRecord]:
        sql = "SELECT * FROM edits WHERE undone=0"
        params: list[Any] = []
        if turn is not None:
            sql += " AND turn=?"
            params.append(turn)
        if session_id is not None:
            sql += " AND session_id=?"
            params.append(session_id)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            return [_row_to_record(row) for row in conn.execute(sql, params).fetchall()]

    def turns(self, session_id: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
        """按轮次聚合：每轮改了哪些文件、几次。"""
        sql = "SELECT turn, MIN(ts) AS ts, COUNT(*) AS n, GROUP_CONCAT(DISTINCT path) AS paths"
        sql += " FROM edits WHERE undone=0 AND turn IS NOT NULL"
        params: list[Any] = []
        if session_id is not None:
            sql += " AND session_id=?"
            params.append(session_id)
        sql += " GROUP BY turn ORDER BY turn DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            {
                "turn": row["turn"],
                "files": len(str(row["paths"]).split(",")) if row["paths"] else 0,
                "edits": row["n"],
                "paths": str(row["paths"] or "").split(","),
                "at": time.strftime("%H:%M:%S", time.localtime(row["ts"] or 0)),
            }
            for row in rows
        ]

    # ── diff ───────────────────────────────────────────────

    def diff(
        self,
        turn: int | None = None,
        path: str | None = None,
        max_lines: int = 200,
        session_id: str | None = None,
    ) -> str:
        """某一轮（或某个文件）改动前 → 现在的 unified diff。

        ``session_id`` 是必要的：每个作业的轮次都从 1 开始，只按 turn 过滤会把
        另一个会话的第 3 轮混进来。
        """
        sql = "SELECT * FROM edits WHERE undone=0"
        params: list[Any] = []
        if turn is not None:
            sql += " AND turn=?"
            params.append(turn)
        if session_id is not None:
            sql += " AND session_id=?"
            params.append(session_id)
        if path is not None:
            sql += " AND path=?"
            params.append(str(Path(path).resolve()))
        sql += " ORDER BY id ASC"
        with self._connect() as conn:
            rows = [_row_to_record(r) for r in conn.execute(sql, params).fetchall()]
        if not rows:
            return "（没有待查看的改动）"

        # 同一文件多次改动只比最早那次之前 vs 当前
        first: dict[str, EditRecord] = {}
        for record in rows:
            first.setdefault(record.path, record)

        chunks: list[str] = []
        for file_path, record in first.items():
            before = self._read_blob(record.before_sha) if record.before_exists else b""
            try:
                current = Path(file_path).read_bytes()
            except OSError:
                current = b""
            chunks.append(
                _unified(
                    before or b"",
                    current,
                    file_path,
                    record.before_exists,
                    max_lines=max_lines,
                )
            )
        return "\n".join(chunk for chunk in chunks if chunk)

    # ── 撤回 ───────────────────────────────────────────────

    def rewind(
        self,
        turns: int = 1,
        turn: int | None = None,
        session_id: str | None = None,
    ) -> list[str]:
        """退回最近 N 轮的写操作；返回被恢复/删除的文件路径。"""
        if turn is not None:
            target_turns = [turn]
        else:
            rows = self.turns(session_id=session_id, limit=max(1, turns))
            target_turns = [row["turn"] for row in rows]
        if not target_turns:
            return []

        marks = ",".join("?" for _ in target_turns)
        sql = f"SELECT * FROM edits WHERE undone=0 AND turn IN ({marks})"
        params: list[Any] = list(target_turns)
        if session_id is not None:
            # 不过滤会话会把「另一个作业的第 3 轮」一起撤掉——这是数据，不是显示问题
            sql += " AND session_id=?"
            params.append(session_id)
        sql += " ORDER BY id DESC"
        with self._connect() as conn:
            edit_rows = conn.execute(sql, params).fetchall()

        touched: list[str] = []
        for row in edit_rows:
            record = _row_to_record(row)
            target = Path(record.path)
            if record.before_exists:
                data = self._read_blob(record.before_sha)
                if data is None:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            elif target.exists():
                target.unlink()
            touched.append(record.path)
            with self._connect() as conn:
                conn.execute("UPDATE edits SET undone=1 WHERE id=?", (record.id,))
        return touched


def _row_to_record(row: sqlite3.Row) -> EditRecord:
    return EditRecord(
        id=int(row["id"]),
        session_id=row["session_id"],
        turn=row["turn"],
        ts=float(row["ts"] or 0),
        tool=str(row["tool"]),
        path=str(row["path"]),
        before_exists=bool(row["before_exists"]),
        before_sha=row["before_sha"],
        after_sha=row["after_sha"],
        undone=bool(row["undone"]),
    )


def _unified(
    before: bytes,
    after: bytes,
    path: str,
    existed: bool,
    max_lines: int = 200,
) -> str:
    """把前后内容压成带上下文的 unified diff；二进制直接给一行说明。"""
    if b"\x00" in before or b"\x00" in after:
        return f"{path}: 二进制文件，内容已保存，未生成 diff"
    import difflib

    old = before.decode("utf-8", "replace").splitlines(keepends=True)
    new = after.decode("utf-8", "replace").splitlines(keepends=True)
    label = path if existed else f"{path}（新建）"
    lines = list(difflib.unified_diff(old, new, fromfile=f"a/{label}", tofile=f"b/{path}", n=2))
    if not lines:
        return ""
    if len(lines) > max_lines:
        lines = lines[:max_lines] + [f"...（diff 过长，已截断，共 {len(lines)} 行）\n"]
    return "".join(lines)


_store: CheckpointStore | None = None
_store_lock = threading.Lock()


def get_checkpoint_store() -> CheckpointStore:
    global _store
    with _store_lock:
        if _store is None:
            _store = CheckpointStore()
        return _store


def record_before(path: str | Path, tool: str) -> int | None:
    """工具写盘前的统一入口；失败只记日志，不阻断工具。"""
    try:
        return get_checkpoint_store().record_before(path, tool)
    except Exception:  # pragma: no cover - 检查点不能挡住正常写盘
        return None


def record_after(edit_id: int | None, path: str | Path) -> None:
    with contextlib.suppress(Exception):  # pragma: no cover - 记账失败不影响写盘
        get_checkpoint_store().record_after(edit_id, path)
