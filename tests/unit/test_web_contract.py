"""Web 契约测试：web/contract.json 必须与 Python 的字段声明一致。

前端类型是生成的，不是手写的；这个测试保证"Python 改了、前端没跟上"会失败，
而不是等到页面上字段变 undefined 才发现。
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "web" / "contract.json"
EXPORTER = ROOT / "scripts" / "export_web_contract.py"


def test_contract_file_exists():
    assert CONTRACT.is_file(), "缺少 web/contract.json，运行 scripts/export_web_contract.py"


def test_contract_matches_exporter():
    result = subprocess.run(
        [sys.executable, str(EXPORTER), "--check"],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, (
        f"契约过期：{result.stderr.strip()}\n"
        f"修复：python3 scripts/export_web_contract.py && cd web && pnpm gen"
    )


def test_contract_contains_schedule_surface():
    data = json.loads(CONTRACT.read_text(encoding="utf-8"))
    schedule = data["schedule"]
    assert schedule["base_path"] == "/api/features/schedule"
    assert schedule["actions"] == [
        "meta",
        "list",
        "get",
        "runs",
        "create",
        "update",
        "control",
        "run_now",
    ]
    assert "next_run_local" in schedule["task_fields"]
    assert schedule["run_fields"]["output"] == "string"
    assert any(route["path"] == "/api/features/{module}/{action}" for route in data["routes"])


def test_generated_types_are_in_sync_with_contract():
    """generated.ts 的字段名必须能在 contract 里找到（防止只跑了生成器的一半）。"""
    generated = ROOT / "web" / "packages" / "butler-client" / "src" / "generated.ts"
    assert generated.is_file(), "缺少 generated.ts，运行 cd web && pnpm gen"
    text = generated.read_text(encoding="utf-8")
    data = json.loads(CONTRACT.read_text(encoding="utf-8"))
    for name in data["schedule"]["task_fields"]:
        assert f"  {name}:" in text, f"generated.ts 缺少任务字段 {name}"
    for name in data["schedule"]["run_fields"]:
        assert f"  {name}:" in text, f"generated.ts 缺少运行字段 {name}"
