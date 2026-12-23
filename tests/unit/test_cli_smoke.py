"""统一 CLI 入口的最小冒烟测试。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(PROJECT_ROOT)
    return subprocess.run(
        [sys.executable, "-m", "butler", *args],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_cli_help_smoke():
    result = _run_cli("--help")

    assert result.returncode == 0, result.stderr
    assert "butler doctor" in result.stdout


def test_cli_doctor_smoke():
    result = _run_cli("doctor")

    assert result.returncode == 0, result.stderr
    assert "Doctor" in result.stdout


def test_cli_functional_subcommand_falls_back_to_legacy_cli(tmp_path):
    (tmp_path / "marker.txt").write_text("ok", encoding="utf-8")

    result = _run_cli("file", "--op", "list", "--path", str(tmp_path))

    assert result.returncode == 0, result.stderr
    assert "marker.txt" in result.stdout


def test_launcher_routes_functional_subcommand_through_unified_entry(tmp_path):
    (tmp_path / "marker.txt").write_text("ok", encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(PROJECT_ROOT)

    result = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "butler_launcher.py"),
            "file",
            "--op",
            "list",
            "--path",
            str(tmp_path),
        ],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, result.stderr
    assert "marker.txt" in result.stdout
