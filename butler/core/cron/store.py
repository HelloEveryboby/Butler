"""定时任务的持久化 — 任务定义与运行记录落在同一个 SQLite 文件里。

旧实现把任务写进 ``data/scheduled_tasks.json``，只有 ``{id, interval, next_run}``，
既没有"这次跑成什么样"，也没有历史。这里换成两张表：

    schedule_tasks   计划本身（指令、时区、运行于哪个会话、通知偏好、下次时间）
    schedule_runs    每次执行的记录（状态、耗时、输出摘要、错误、触发来源）

运行记录是"结果"的唯一来源：Agent 被问到"上次跑成什么样"时读表，而不是根据
任务指令猜。
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from butler.core.constants import SCHEDULED_TASKS_DB

if TYPE_CHECKING:  # 只用于注解，运行时不引入
    from datetime import datetime

DEFAULT_DB_PATH = SCHEDULED_TASKS_DB

# 运行状态：与 cc-haha 桌面端日志里展示的四态一致
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
STATUS_TIMEOUT = "timeout"
STATUS_DEFERRED = "deferred"
# 执行型任务遇到"要花钱但策略没放行"这类必须人点头的动作：不算失败，也不算做成
STATUS_NEEDS_CONFIRM = "needs_confirmation"

TERMINAL_STATUSES = (STATUS_DONE, STATUS_FAILED, STATUS_TIMEOUT, STATUS_NEEDS_CONFIRM)

# 运行于
MODE_CONTINUE = "continue"  # 继续已有会话（沿用该会话的模型/权限/工作目录）
MODE_NEW = "new"  # 每次开启新会话
MODE_STANDALONE = "standalone"  # 独立任务（沿用现有设置，旧任务升级后的默认）
MODES = (MODE_CONTINUE, MODE_NEW, MODE_STANDALONE)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS schedule_tasks (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    description     TEXT NOT NULL DEFAULT '',
    prompt          TEXT NOT NULL,
    schedule_json   TEXT NOT NULL,
    timezone        TEXT NOT NULL DEFAULT 'Asia/Shanghai',
    mode            TEXT NOT NULL DEFAULT 'standalone',
    session_id      TEXT,
    model           TEXT,
    workdir         TEXT,
    worktree        INTEGER NOT NULL DEFAULT 0,
    notify_policy   TEXT NOT NULL DEFAULT 'important',
    notify_channel  TEXT NOT NULL DEFAULT 'desktop',
    policy_json     TEXT NOT NULL DEFAULT '{}',
    enabled         INTEGER NOT NULL DEFAULT 1,
    created_at      REAL NOT NULL,
    updated_at      REAL NOT NULL,
    next_run        REAL,
    last_run        REAL,
    last_status     TEXT,
    last_error      TEXT,
    missed_count    INTEGER NOT NULL DEFAULT 0,
    deferrals       INTEGER NOT NULL DEFAULT 0,
    deleted         INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS schedule_runs (
    id              TEXT PRIMARY KEY,
    task_id         TEXT NOT NULL,
    task_name       TEXT NOT NULL DEFAULT '',
    trigger         TEXT NOT NULL DEFAULT 'auto',
    status          TEXT NOT NULL,
    started_at      REAL NOT NULL,
    finished_at     REAL,
    duration_ms     INTEGER,
    output          TEXT,
    error           TEXT,
    evidence        TEXT,
    session_id      TEXT,
    missed          INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_runs_task ON schedule_runs(task_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_tasks_due ON schedule_tasks(deleted, enabled, next_run);

-- 跨次记忆：执行型任务要能记住"这周已经领过""上次下单的地址"，
-- 不靠翻聊天记录，也不靠模型自己记。
-- 固定步骤：一次跑通之后固化成"不用模型重放"的动作列表
CREATE TABLE IF NOT EXISTS schedule_recipes (
    task_id         TEXT PRIMARY KEY,
    version         INTEGER NOT NULL DEFAULT 1,
    steps_json      TEXT NOT NULL,
    expect_json     TEXT NOT NULL DEFAULT '[]',
    enabled         INTEGER NOT NULL DEFAULT 1,
    source_run      TEXT,
    created_at      REAL NOT NULL,
    updated_at      REAL NOT NULL,
    success_count   INTEGER NOT NULL DEFAULT 0,
    fail_count      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS schedule_state (
    task_id         TEXT NOT NULL,
    key             TEXT NOT NULL,
    value           TEXT NOT NULL,
    updated_at      REAL NOT NULL,
    PRIMARY KEY (task_id, key)
);
"""

# 旧库升级：CREATE TABLE IF NOT EXISTS 不会补列，这里按需 ALTER
_TASK_MIGRATIONS = {
    "policy_json": "TEXT NOT NULL DEFAULT '{}'",
}
_RUN_MIGRATIONS = {
    "evidence": "TEXT",
}


@dataclass
class ScheduledTask:
    id: str
    name: str
    prompt: str
    schedule: dict[str, Any]
    description: str = ""
    timezone: str = "Asia/Shanghai"
    mode: str = MODE_STANDALONE
    session_id: str | None = None
    model: str | None = None
    workdir: str | None = None
    worktree: bool = False
    notify_policy: str = "important"
    notify_channel: str = "desktop"
    policy: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True
    created_at: float = 0.0
    updated_at: float = 0.0
    next_run: float | None = None
    last_run: float | None = None
    last_status: str | None = None
    last_error: str | None = None
    missed_count: int = 0
    deferrals: int = 0
    deleted: bool = False

    def label(self) -> str:
        return f"{self.name}（{self.id}）"

    @property
    def active(self) -> bool:
        return self.enabled and not self.deleted

    def summary(self) -> dict[str, Any]:
        from butler.core.cron.policy import TaskPolicy
        from butler.core.cron.schedule import Schedule

        try:
            plan = Schedule.from_dict(self.schedule).describe()
        except Exception:  # pragma: no cover - 存储损坏时不要让列表炸掉
            plan = str(self.schedule)
        policy = TaskPolicy.from_dict(self.policy)
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "plan": plan,
            "timezone": self.timezone,
            "mode": self.mode,
            "session_id": self.session_id,
            "notify_policy": self.notify_policy,
            "policy": policy.as_dict(),
            "policy_text": policy.describe(),
            "enabled": self.enabled,
            "deleted": self.deleted,
            "next_run": self.next_run,
            "last_run": self.last_run,
            "last_status": self.last_status,
            "missed_count": self.missed_count,
            "deferrals": self.deferrals,
        }


@dataclass
class RunRecord:
    id: str
    task_id: str
    status: str
    started_at: float
    task_name: str = ""
    trigger: str = "auto"
    finished_at: float | None = None
    duration_ms: int | None = None
    output: str | None = None
    error: str | None = None
    evidence: list[str] = field(default_factory=list)
    session_id: str | None = None
    missed: int = 0
    meta: dict[str, Any] = field(default_factory=dict)

    def summary(self, *, output_limit: int = 800) -> dict[str, Any]:
        text = self.output or ""
        truncated = len(text) > output_limit
        return {
            "run_id": self.id,
            "task_id": self.task_id,
            "task_name": self.task_name,
            "status": self.status,
            "trigger": self.trigger,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_ms": self.duration_ms,
            "session_id": self.session_id,
            "missed": self.missed,
            "evidence": list(self.evidence),
            "output": text[:output_limit],
            "output_truncated": truncated,
            "output_length": len(text),
            "error": self.error,
        }


class ScheduleStore:
    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
            _migrate(conn)

    # -- 连接 ------------------------------------------------------------- #

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    # -- 任务 ------------------------------------------------------------- #

    def create(
        self,
        *,
        name: str,
        prompt: str,
        schedule: dict[str, Any],
        task_id: str | None = None,
        **fields: Any,
    ) -> ScheduledTask:
        from butler.core.cron.schedule import Schedule

        plan = Schedule.from_dict(schedule)
        now = time.time()
        task = ScheduledTask(
            id=task_id or f"task_{uuid.uuid4().hex[:10]}",
            name=(name or "").strip() or "未命名任务",
            prompt=(prompt or "").strip(),
            schedule=plan.to_dict(),
            description=str(fields.get("description") or ""),
            timezone=plan.timezone,
            mode=_coerce_mode(fields.get("mode")),
            session_id=fields.get("session_id"),
            model=fields.get("model"),
            workdir=fields.get("workdir"),
            worktree=bool(fields.get("worktree")),
            notify_policy=str(fields.get("notify_policy") or "important"),
            notify_channel=str(fields.get("notify_channel") or "desktop"),
            policy=_coerce_policy(fields.get("policy")),
            enabled=bool(fields.get("enabled", True)),
            created_at=now,
            updated_at=now,
        )
        if task.mode == MODE_CONTINUE and not task.session_id:
            task.mode = MODE_NEW
        task.next_run = _timestamp(plan.next_after(_from_ts(now), inclusive=True))
        self.save(task)
        return task

    def save(self, task: ScheduledTask) -> ScheduledTask:
        task.updated_at = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO schedule_tasks (
                    id, name, description, prompt, schedule_json, timezone, mode,
                    session_id, model, workdir, worktree, notify_policy,
                    notify_channel, policy_json, enabled, created_at, updated_at, next_run,
                    last_run, last_status, last_error, missed_count, deferrals, deleted
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    description=excluded.description,
                    prompt=excluded.prompt,
                    schedule_json=excluded.schedule_json,
                    timezone=excluded.timezone,
                    mode=excluded.mode,
                    session_id=excluded.session_id,
                    model=excluded.model,
                    workdir=excluded.workdir,
                    worktree=excluded.worktree,
                    notify_policy=excluded.notify_policy,
                    notify_channel=excluded.notify_channel,
                    policy_json=excluded.policy_json,
                    enabled=excluded.enabled,
                    updated_at=excluded.updated_at,
                    next_run=excluded.next_run,
                    last_run=excluded.last_run,
                    last_status=excluded.last_status,
                    last_error=excluded.last_error,
                    missed_count=excluded.missed_count,
                    deferrals=excluded.deferrals,
                    deleted=excluded.deleted
                """,
                (
                    task.id,
                    task.name,
                    task.description,
                    task.prompt,
                    json.dumps(task.schedule, ensure_ascii=False),
                    task.timezone,
                    task.mode,
                    task.session_id,
                    task.model,
                    task.workdir,
                    1 if task.worktree else 0,
                    task.notify_policy,
                    task.notify_channel,
                    json.dumps(task.policy or {}, ensure_ascii=False),
                    1 if task.enabled else 0,
                    task.created_at,
                    task.updated_at,
                    task.next_run,
                    task.last_run,
                    task.last_status,
                    task.last_error,
                    task.missed_count,
                    task.deferrals,
                    1 if task.deleted else 0,
                ),
            )
        return task

    def get(self, task_id: str) -> ScheduledTask | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM schedule_tasks WHERE id = ?", (task_id,)).fetchone()
        return _row_to_task(row) if row else None

    def find_by_name(self, name: str) -> ScheduledTask | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM schedule_tasks WHERE name = ? AND deleted = 0 "
                "ORDER BY created_at DESC LIMIT 1",
                (name,),
            ).fetchone()
        return _row_to_task(row) if row else None

    def list_tasks(
        self, *, include_deleted: bool = False, enabled_only: bool = False
    ) -> list[ScheduledTask]:
        sql = "SELECT * FROM schedule_tasks"
        clauses: list[str] = []
        if not include_deleted:
            clauses.append("deleted = 0")
        if enabled_only:
            clauses.append("enabled = 1")
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at ASC"
        with self._connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [_row_to_task(row) for row in rows]

    def due(self, now: float, *, limit: int = 20) -> list[ScheduledTask]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM schedule_tasks WHERE deleted = 0 AND enabled = 1 "
                "AND next_run IS NOT NULL AND next_run <= ? "
                "ORDER BY next_run ASC LIMIT ?",
                (now, limit),
            ).fetchall()
        return [_row_to_task(row) for row in rows]

    def set_enabled(self, task_id: str, enabled: bool) -> ScheduledTask | None:
        task = self.get(task_id)
        if task is None:
            return None
        task.enabled = enabled
        if enabled and not task.next_run:
            from butler.core.cron.schedule import Schedule

            task.next_run = _timestamp(
                Schedule.from_dict(task.schedule).next_after(_from_ts(time.time()))
            )
        return self.save(task)

    def soft_delete(self, task_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE schedule_tasks SET deleted = 1, enabled = 0, next_run = NULL, "
                "updated_at = ? WHERE id = ?",
                (time.time(), task_id),
            )
        return cur.rowcount > 0

    # -- 运行记录 --------------------------------------------------------- #

    def start_run(
        self,
        task: ScheduledTask,
        *,
        trigger: str = "auto",
        started_at: float | None = None,
        missed: int = 0,
    ) -> RunRecord:
        run = RunRecord(
            id=f"run_{uuid.uuid4().hex[:10]}",
            task_id=task.id,
            task_name=task.name,
            status=STATUS_RUNNING,
            started_at=started_at if started_at is not None else time.time(),
            trigger=trigger,
            missed=missed,
        )
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO schedule_runs (id, task_id, task_name, trigger, status, "
                "started_at, session_id, missed) VALUES (?,?,?,?,?,?,?,?)",
                (
                    run.id,
                    run.task_id,
                    run.task_name,
                    run.trigger,
                    run.status,
                    run.started_at,
                    None,
                    run.missed,
                ),
            )
        return run

    def finish_run(
        self,
        run: RunRecord,
        *,
        status: str,
        output: str | None = None,
        error: str | None = None,
        evidence: list[str] | None = None,
        session_id: str | None = None,
        finished_at: float | None = None,
    ) -> RunRecord:
        run.status = status
        run.output = output
        run.error = error
        if evidence is not None:
            run.evidence = list(evidence)
        run.session_id = session_id or run.session_id
        run.finished_at = finished_at if finished_at is not None else time.time()
        run.duration_ms = int(max(0.0, run.finished_at - run.started_at) * 1000)
        with self._connect() as conn:
            conn.execute(
                "UPDATE schedule_runs SET status=?, finished_at=?, duration_ms=?, "
                "output=?, error=?, evidence=?, session_id=? WHERE id=?",
                (
                    run.status,
                    run.finished_at,
                    run.duration_ms,
                    run.output,
                    run.error,
                    json.dumps(run.evidence, ensure_ascii=False),
                    run.session_id,
                    run.id,
                ),
            )
        return run

    def record_deferred(
        self,
        task: ScheduledTask,
        *,
        reason: str,
        now: float,
        until: float,
    ) -> RunRecord:
        """会话忙时不留一条"失败"，而是记一次延后，并推后下次时间。"""
        run = RunRecord(
            id=f"run_{uuid.uuid4().hex[:10]}",
            task_id=task.id,
            task_name=task.name,
            status=STATUS_DEFERRED,
            started_at=now,
            finished_at=now,
            trigger="auto",
            error=reason,
        )
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO schedule_runs (id, task_id, task_name, trigger, status, "
                "started_at, finished_at, duration_ms, error) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    run.id,
                    run.task_id,
                    run.task_name,
                    run.trigger,
                    run.status,
                    run.started_at,
                    run.finished_at,
                    0,
                    reason,
                ),
            )
        task.deferrals += 1
        task.next_run = until
        self.save(task)
        return run

    def recent_runs(self, task_id: str, *, limit: int = 10) -> list[RunRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM schedule_runs WHERE task_id = ? ORDER BY started_at DESC LIMIT ?",
                (task_id, limit),
            ).fetchall()
        return [_row_to_run(row) for row in rows]

    def runs_since(self, since: float, *, limit: int = 100) -> list[RunRecord]:
        """跨任务查询某时刻之后的运行记录（「今日」与「活动」页用）。"""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM schedule_runs WHERE started_at >= ? "
                "ORDER BY started_at DESC LIMIT ?",
                (float(since), max(1, int(limit))),
            ).fetchall()
        return [_row_to_run(row) for row in rows]

    def get_run(self, run_id: str) -> RunRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM schedule_runs WHERE id = ?", (run_id,)).fetchone()
        return _row_to_run(row) if row else None

    def running_runs(self) -> list[RunRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM schedule_runs WHERE status = ? ORDER BY started_at ASC",
                (STATUS_RUNNING,),
            ).fetchall()
        return [_row_to_run(row) for row in rows]

    def sweep_stale(self, now: float, timeout_seconds: float) -> list[RunRecord]:
        """把卡住的"运行中"收尾成超时，避免日志永远显示正在跑。"""
        stale = [run for run in self.running_runs() if now - run.started_at > timeout_seconds]
        for run in stale:
            self.finish_run(
                run,
                status=STATUS_TIMEOUT,
                error=f"执行超过 {int(timeout_seconds)} 秒仍未结束，判定超时",
            )
        return stale

    # -- 固定步骤（recipe） ------------------------------------------------ #

    def recipe_get(self, task_id: str) -> Any:
        from butler.core.cron.recipe import Recipe

        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM schedule_recipes WHERE task_id = ?", (task_id,)
            ).fetchone()
        if row is None:
            return None
        return Recipe(
            task_id=row["task_id"],
            steps=_json_list(row["steps_json"]),
            expect=[str(item) for item in _json_list(row["expect_json"])],
            version=int(row["version"]),
            enabled=bool(row["enabled"]),
            source_run=row["source_run"],
            success_count=int(row["success_count"]),
            fail_count=int(row["fail_count"]),
            created_at=float(row["created_at"]),
        )

    def recipe_save(
        self,
        task_id: str,
        steps: list[dict[str, Any]],
        expect: list[str],
        *,
        source_run: str | None = None,
    ) -> Any:
        from butler.core.cron.recipe import Recipe

        if not steps or not expect:
            raise ValueError("recipe 需要非空 steps 与 expect（没有校验条件就不算固定步骤）")
        now = time.time()
        existing = self.recipe_get(task_id)
        version = (existing.version + 1) if existing else 1
        created = existing.created_at if existing else now
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO schedule_recipes (task_id, version, steps_json, expect_json, "
                "enabled, source_run, created_at, updated_at) VALUES (?,?,?,?,1,?,?,?) "
                "ON CONFLICT(task_id) DO UPDATE SET version=excluded.version, "
                "steps_json=excluded.steps_json, expect_json=excluded.expect_json, "
                "enabled=1, source_run=excluded.source_run, updated_at=excluded.updated_at",
                (
                    task_id,
                    version,
                    json.dumps(steps, ensure_ascii=False),
                    json.dumps(expect, ensure_ascii=False),
                    source_run,
                    created,
                    now,
                ),
            )
        return Recipe(
            task_id=task_id,
            steps=steps,
            expect=expect,
            version=version,
            enabled=True,
            source_run=source_run,
        )

    def recipe_feedback(self, task_id: str, *, ok: bool) -> None:
        column = "success_count" if ok else "fail_count"
        with self._connect() as conn:
            conn.execute(
                f"UPDATE schedule_recipes SET {column} = {column} + 1, updated_at = ? "
                "WHERE task_id = ?",
                (time.time(), task_id),
            )

    def recipe_set_expect(self, task_id: str, expect: list[str]) -> bool:
        clean = [str(item).strip() for item in expect if str(item).strip()]
        if not clean:
            return False
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE schedule_recipes SET expect_json = ?, enabled = 1, updated_at = ? "
                "WHERE task_id = ?",
                (json.dumps(clean, ensure_ascii=False), time.time(), task_id),
            )
        return cur.rowcount > 0

    def recipe_set_enabled(self, task_id: str, enabled: bool) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE schedule_recipes SET enabled = ?, updated_at = ? WHERE task_id = ?",
                (1 if enabled else 0, time.time(), task_id),
            )
        return cur.rowcount > 0

    def recipe_clear(self, task_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM schedule_recipes WHERE task_id = ?", (task_id,))
        return cur.rowcount > 0

    # -- 跨次记忆（执行型任务的幂等依据） ---------------------------------- #

    def state_get(self, task_id: str, key: str, default: Any = None) -> Any:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM schedule_state WHERE task_id = ? AND key = ?",
                (task_id, key),
            ).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except (TypeError, ValueError):  # pragma: no cover - 手写坏值时别炸
            return row["value"]

    def state_set(self, task_id: str, key: str, value: Any) -> Any:
        payload = json.dumps(value, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO schedule_state (task_id, key, value, updated_at) VALUES (?,?,?,?) "
                "ON CONFLICT(task_id, key) DO UPDATE SET value=excluded.value, "
                "updated_at=excluded.updated_at",
                (task_id, key, payload, time.time()),
            )
        return value

    def state_delete(self, task_id: str, key: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM schedule_state WHERE task_id = ? AND key = ?",
                (task_id, key),
            )
        return cur.rowcount > 0

    def state_items(self, task_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT key, value FROM schedule_state WHERE task_id = ? ORDER BY key",
                (task_id,),
            ).fetchall()
        out: dict[str, Any] = {}
        for row in rows:
            try:
                out[row["key"]] = json.loads(row["value"])
            except (TypeError, ValueError):  # pragma: no cover
                out[row["key"]] = row["value"]
        return out


def _from_ts(value: float) -> datetime:
    from datetime import datetime
    from datetime import timezone as _tz

    return datetime.fromtimestamp(value, tz=_tz.utc)


def _timestamp(value: datetime | None) -> float | None:
    return None if value is None else value.timestamp()


def _coerce_mode(value: Any) -> str:
    mode = str(value or MODE_STANDALONE)
    return mode if mode in MODES else MODE_STANDALONE


def _coerce_policy(value: Any) -> dict[str, Any]:
    from butler.core.cron.policy import TaskPolicy

    return TaskPolicy.from_dict(value).as_dict()


def _migrate(conn: sqlite3.Connection) -> None:
    """老库补列：``CREATE TABLE IF NOT EXISTS`` 不会给已存在的表加字段。"""
    for table, columns in (
        ("schedule_tasks", _TASK_MIGRATIONS),
        ("schedule_runs", _RUN_MIGRATIONS),
    ):
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for name, ddl in columns.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")


def _row_to_task(row: sqlite3.Row) -> ScheduledTask:
    return ScheduledTask(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        prompt=row["prompt"],
        schedule=json.loads(row["schedule_json"]),
        timezone=row["timezone"],
        mode=row["mode"],
        session_id=row["session_id"],
        model=row["model"],
        workdir=row["workdir"],
        worktree=bool(row["worktree"]),
        notify_policy=row["notify_policy"],
        notify_channel=row["notify_channel"],
        policy=_row_policy(row),
        enabled=bool(row["enabled"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        next_run=row["next_run"],
        last_run=row["last_run"],
        last_status=row["last_status"],
        last_error=row["last_error"],
        missed_count=row["missed_count"],
        deferrals=row["deferrals"],
        deleted=bool(row["deleted"]),
    )


def _row_to_run(row: sqlite3.Row) -> RunRecord:
    return RunRecord(
        id=row["id"],
        task_id=row["task_id"],
        task_name=row["task_name"],
        trigger=row["trigger"],
        status=row["status"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        duration_ms=row["duration_ms"],
        output=row["output"],
        error=row["error"],
        evidence=_row_evidence(row),
        session_id=row["session_id"],
        missed=row["missed"],
    )


def _json_list(raw: Any) -> list[Any]:
    try:
        data = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return data if isinstance(data, list) else []


def _row_policy(row: sqlite3.Row) -> dict[str, Any]:
    try:
        keys = row.keys()
    except AttributeError:  # pragma: no cover
        return {}
    if "policy_json" not in keys:
        return {}
    try:
        data = json.loads(row["policy_json"] or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _row_evidence(row: sqlite3.Row) -> list[str]:
    try:
        keys = row.keys()
    except AttributeError:  # pragma: no cover
        return []
    if "evidence" not in keys:
        return []
    try:
        data = json.loads(row["evidence"] or "[]")
    except (TypeError, ValueError):
        return []
    return [str(item) for item in data] if isinstance(data, list) else []


_default_store: ScheduleStore | None = None


def get_store() -> ScheduleStore:
    """进程内单例，避免工具调用之间反复建表。"""
    global _default_store
    if _default_store is None:
        _default_store = ScheduleStore()
    return _default_store
