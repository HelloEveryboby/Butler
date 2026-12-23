"""数据库迁移与 doctor 自愈的最小回归测试。"""

from __future__ import annotations

import sqlite3

from butler.cli import doctor_cmd
from butler.core.db_migrations import DatabaseMigrationRunner


CRITICAL_TABLES = {"users", "tasks", "packages", "memory", "applied_migrations"}


def _tables(db_path):
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    finally:
        conn.close()
    return {row[0] for row in rows}


def test_migrations_create_critical_tables_and_are_idempotent(tmp_path):
    db_path = tmp_path / "long_memory.db"
    runner = DatabaseMigrationRunner(str(db_path))

    runner.run_migrations()
    assert CRITICAL_TABLES <= _tables(db_path)

    # 再次运行不应重复执行或重置数据。
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "INSERT INTO users (id, name) VALUES (?, ?)", ("u1", "Alice")
        )
        conn.commit()
    finally:
        conn.close()

    runner.run_migrations()

    conn = sqlite3.connect(str(db_path))
    try:
        count = conn.execute(
            "SELECT COUNT(*) FROM users WHERE id = 'u1'"
        ).fetchone()[0]
        applied = conn.execute(
            "SELECT COUNT(*) FROM applied_migrations"
        ).fetchone()[0]
    finally:
        conn.close()
    assert count == 1
    assert applied == 4


def test_doctor_applies_migrations_before_reporting(tmp_path, capsys):
    db_path = tmp_path / "long_memory.db"

    doctor_cmd.run_doctor(db_path)

    output = capsys.readouterr().out
    assert CRITICAL_TABLES <= _tables(db_path)
    assert "缺失关键数据表" not in output
    assert "所有 v2.0 关键数据表均已存在" in output
