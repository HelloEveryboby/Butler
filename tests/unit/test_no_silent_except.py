"""静默异常契约测试（第 12 轮 P1-2）。

守护 butler/ + package/ 不再出现 pass-only except，
以及循环内不得吞掉 KeyboardInterrupt / SystemExit（中断必须有效）。

对应整改方案：docs/REMAINING_PLAN.md -> P1-2。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check_pass_except.py"


def _load_guard():
    spec = importlib.util.spec_from_file_location("check_pass_except", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


guard = _load_guard()


def test_no_pass_only_except():
    """except 处理器体不允许只有 pass：必须补日志或明确降级返回值。"""
    result = guard.scan()
    offenders = [v["at"] for v in result["violations"]]
    assert not offenders, (
        "发现静默异常（pass-only except）:\n  "
        + "\n  ".join(offenders)
        + "\n修复：logger.debug(..., exc_info=True) 或明确降级返回值；"
        "确需静默请登记 scripts/check_pass_except.py 的 PASS_EXCEPT_ALLOWLIST 并注明原因。"
    )


def test_no_swallowed_interrupt_in_loops():
    """循环内的 KeyboardInterrupt/SystemExit 必须显式中断，否则 Ctrl+C 失效。"""
    result = guard.scan()
    offenders = [v["at"] for v in result["forbidden"]]
    assert not offenders, (
        "循环内吞掉了 KeyboardInterrupt/SystemExit:\n  " + "\n  ".join(offenders)
    )


def test_allowlist_entries_have_reasons():
    result = guard.scan()
    assert not result["stale_allowlist"], (
        f"PASS_EXCEPT_ALLOWLIST 存在过期条目（对应代码已修复）: {result['stale_allowlist']}"
    )
    bad = [k for k, reason in guard.PASS_EXCEPT_ALLOWLIST.items() if not reason.strip()]
    assert not bad, f"PASS_EXCEPT_ALLOWLIST 缺少原因说明: {bad}"
