"""测试质量守护脚本的自我测试。

`scripts/check_test_quality.py` 会拦住「假测试」，这个文件保证它自己不会失灵：
拦住该拦的，放过该放的。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import check_test_quality as ctq  # noqa: E402


def _write(root: Path, rel: str, body: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def test_flags_test_file_without_cases(tmp_path):
    _write(tmp_path, "verification/test_fake.py", 'print("只是打印，没有断言")\n')
    problems = ctq.check(tmp_path)
    assert any("test_fake.py" in p and "没有任何 test_ 用例" in p for p in problems)


def test_accepts_function_style_tests(tmp_path):
    _write(tmp_path, "tests/unit/test_ok.py", "def test_x():\n    assert True\n")
    assert ctq.check(tmp_path) == []


def test_accepts_plain_class_style_tests(tmp_path):
    body = "class TestThing:\n    def test_a(self):\n        assert 1 == 1\n"
    _write(tmp_path, "tests/unit/test_cls.py", body)
    assert ctq.check(tmp_path) == []


def test_accepts_unittest_style_tests(tmp_path):
    body = (
        "import unittest\n\n"
        "class MyCase(unittest.TestCase):\n"
        "    def test_a(self):\n"
        "        self.assertTrue(True)\n"
    )
    _write(tmp_path, "tests/unit/test_ut.py", body)
    assert ctq.check(tmp_path) == []


def test_flags_verify_script_in_verification_root(tmp_path):
    _write(tmp_path, "verification/verify_ui.py", "print('screenshot')\n")
    problems = ctq.check(tmp_path)
    assert any("verify_ui.py" in p and "verification/manual/" in p for p in problems)


def test_accepts_verify_script_under_manual(tmp_path):
    _write(tmp_path, "verification/manual/verify_ui.py", "print('screenshot')\n")
    assert ctq.check(tmp_path) == []


def test_flags_test_case_hidden_in_manual_dir(tmp_path):
    _write(tmp_path, "verification/manual/test_hidden.py", "def test_x():\n    assert True\n")
    problems = ctq.check(tmp_path)
    assert any("test_hidden.py" in p and "manual" in p for p in problems)


def test_repository_is_clean():
    """仓库当前状态必须通过，防止回退时把人工脚本又塞回 verification/ 根目录。"""
    problems = ctq.check(ctq.REPO_ROOT)
    assert problems == [], "\n".join(problems)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
