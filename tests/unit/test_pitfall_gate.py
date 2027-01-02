"""踩坑闸门脚本的自我测试。

`scripts/check_pitfalls.py` 负责拦住「修了坑不留守卫」与「fix 提交不带踩坑引用」，
这个文件保证它该拦的拦得住、该放的放得过。
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import check_pitfalls as cp  # noqa: E402
import install_git_hooks as igh  # noqa: E402


def _write(root: Path, rel: str, body: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def _registry(*entries: str) -> str:
    return "version = 1\n\n" + "\n\n".join(entries) + "\n"


def _entry(
    pid: str, kind: str, guard: str, status: str = "guarded", recorded: str = "2027-01-02"
) -> str:
    return (
        "[[pitfall]]\n"
        f'id = "{pid}"\n'
        'title = "测试用坑"\n'
        f'guard_kind = "{kind}"\n'
        f'guard = "{guard}"\n'
        f'status = "{status}"\n'
        f'recorded_at = "{recorded}"\n'
    )


def _base_repo(tmp_path: Path) -> Path:
    _write(tmp_path, "tests/unit/test_demo.py", "def test_ok():\n    assert 1 + 1 == 2\n")
    _write(tmp_path, "scripts/gate_ok.py", "raise SystemExit(0)\n")
    _write(tmp_path, "AGENTS.md", "<!-- pitfall:P-2027-099 -->\n- 规矩\n")
    return tmp_path


def test_valid_test_gate_and_rule_guards_pass(tmp_path):
    repo = _base_repo(tmp_path)
    _write(
        repo,
        "docs/pitfalls.toml",
        _registry(
            _entry("P-2027-001", "test", "tests/unit/test_demo.py::test_ok"),
            _entry("P-2027-002", "gate", "scripts/gate_ok.py"),
            _entry("P-2027-003", "rule", "AGENTS.md#pitfall:P-2027-099"),
        ),
    )
    problems, warnings = cp.check(repo, run_guards=True)
    assert problems == []
    assert warnings == []


def test_missing_guard_test_is_rejected(tmp_path):
    repo = _base_repo(tmp_path)
    _write(
        repo,
        "docs/pitfalls.toml",
        _registry(_entry("P-2027-001", "test", "tests/unit/test_demo.py::test_nope")),
    )
    problems, _ = cp.check(repo, run_guards=True)
    assert any("P-2027-001" in p and "失败" in p for p in problems)


def test_skipped_guard_test_is_rejected(tmp_path):
    repo = _base_repo(tmp_path)
    _write(
        repo,
        "tests/unit/test_skip.py",
        "import pytest\n\n@pytest.mark.skip(reason='x')\ndef test_x():\n    assert True\n",
    )
    _write(
        repo,
        "docs/pitfalls.toml",
        _registry(_entry("P-2027-001", "test", "tests/unit/test_skip.py::test_x")),
    )
    problems, _ = cp.check(repo, run_guards=True)
    assert any("P-2027-001" in p and "跳过" in p for p in problems)


def test_failing_gate_script_is_rejected(tmp_path):
    repo = _base_repo(tmp_path)
    _write(repo, "scripts/gate_bad.py", "raise SystemExit(1)\n")
    _write(
        repo, "docs/pitfalls.toml", _registry(_entry("P-2027-002", "gate", "scripts/gate_bad.py"))
    )
    problems, _ = cp.check(repo, run_guards=True)
    assert any("P-2027-002" in p and "守卫脚本未通过" in p for p in problems)


def test_missing_rule_anchor_is_rejected(tmp_path):
    repo = _base_repo(tmp_path)
    _write(
        repo,
        "docs/pitfalls.toml",
        _registry(_entry("P-2027-003", "rule", "AGENTS.md#pitfall:P-2027-404")),
    )
    problems, _ = cp.check(repo, run_guards=True)
    assert any("P-2027-003" in p and "锚点已丢失" in p for p in problems)


def test_open_entry_only_warns_when_stale(tmp_path):
    repo = _base_repo(tmp_path)
    _write(
        repo,
        "docs/pitfalls.toml",
        _registry(_entry("P-2027-002", "test", "", status="open", recorded="2026-12-01")),
    )
    problems, warnings = cp.check(repo, run_guards=True, stale_days=14, today=dt.date(2027, 1, 2))
    assert problems == []
    assert any("P-2027-002" in w and "open" in w for w in warnings)


def test_duplicate_ids_are_rejected(tmp_path):
    repo = _base_repo(tmp_path)
    _write(
        repo,
        "docs/pitfalls.toml",
        _registry(
            _entry("P-2027-001", "test", "tests/unit/test_demo.py::test_ok"),
            _entry("P-2027-001", "test", "tests/unit/test_demo.py::test_ok"),
        ),
    )
    problems, _ = cp.check(repo, run_guards=False)
    assert any("重复" in p for p in problems)


def _msg_repo(tmp_path: Path) -> Path:
    repo = _base_repo(tmp_path)
    _write(
        repo,
        "docs/pitfalls.toml",
        _registry(
            _entry("P-2027-001", "test", "tests/unit/test_demo.py::test_ok"),
            _entry("P-2027-002", "test", "", status="open"),
            _entry("P-2027-003", "rule", "AGENTS.md#pitfall:P-2027-099", status="retired"),
        ),
    )
    return repo


def test_commit_msg_fix_requires_trailer(tmp_path):
    repo = _msg_repo(tmp_path)
    problems = cp.check_commit_message("fix(ui): 修一个回退\n\n说明", repo)
    assert any("缺少踩坑引用" in p for p in problems)


def test_commit_msg_fix_with_guarded_id_passes(tmp_path):
    repo = _msg_repo(tmp_path)
    assert cp.check_commit_message("fix(ui): 修一个回退\n\nPitfall: P-2027-001\n", repo) == []
    assert cp.check_commit_message("fix: 修一个回退\n\nPitfall: P-2027-001\n", repo) == []


def test_commit_msg_fix_with_open_id_is_rejected(tmp_path):
    repo = _msg_repo(tmp_path)
    problems = cp.check_commit_message("fix: 修一个回退\n\nPitfall: P-2027-002\n", repo)
    assert any("open" in p for p in problems)


def test_commit_msg_fix_with_retired_or_unknown_id_is_rejected(tmp_path):
    repo = _msg_repo(tmp_path)
    retired = cp.check_commit_message("fix: 修一个回退\n\nPitfall: P-2027-003\n", repo)
    unknown = cp.check_commit_message("fix: 修一个回退\n\nPitfall: P-2027-777\n", repo)
    assert any("退役" in p for p in retired)
    assert any("未在" in p for p in unknown)


def test_commit_msg_none_needs_reason(tmp_path):
    repo = _msg_repo(tmp_path)
    bad = cp.check_commit_message("fix: 文案错字\n\nPitfall: none\n", repo)
    good = cp.check_commit_message("fix: 文案错字\n\nPitfall: none - 仅文案调整\n", repo)
    assert any("必须写原因" in p for p in bad)
    assert good == []


def test_commit_msg_non_fix_and_merge_are_ignored(tmp_path):
    repo = _msg_repo(tmp_path)
    assert cp.check_commit_message("feat(ui): 新功能", repo) == []
    assert cp.check_commit_message("docs: 改说明", repo) == []
    assert cp.check_commit_message("Merge branch 'main' into ci-green", repo) == []
    assert cp.check_commit_message('Revert "fix: 回退"\n\nThis reverts commit abc.', repo) == []


def test_hook_installer_installs_commit_msg_hook(tmp_path):
    repo = tmp_path
    (repo / ".git").mkdir()
    installed = igh.install(repo)
    assert len(installed) == 3
    assert igh.status(repo) == {"post-merge": True, "post-checkout": True, "commit-msg": True}
    body = (repo / ".git" / "hooks" / "commit-msg").read_text(encoding="utf-8")
    assert "check_pitfalls.py" in body and "--check-commit-msg" in body
    removed = igh.uninstall(repo)
    assert len(removed) == 3
    assert igh.status(repo) == {"post-merge": False, "post-checkout": False, "commit-msg": False}


def test_repository_guards_pass():
    """仓库当前的登记表必须结构合法，且每条 guarded 守卫都要真跑通过。

    CI 的 `pytest tests/unit/` 会执行本用例，因此不改 workflow 文件也能让守卫在 CI 上生效；
    守卫测试被删、被 skip、被改到红，本用例就会失败。
    """
    problems, _ = cp.check(cp.REPO_ROOT, run_guards=True)
    assert problems == [], "\n".join(problems)


def test_main_summary_counts_entries(tmp_path, capsys):
    """防回归：main 的摘要必须统计到登记条目，不能把 problems 列表当 entries。"""
    repo = _base_repo(tmp_path)
    _write(
        repo,
        "docs/pitfalls.toml",
        _registry(
            _entry("P-2027-001", "test", "tests/unit/test_demo.py::test_ok"),
            _entry("P-2027-002", "test", "", status="open"),
        ),
    )
    code = cp.main(["--repo", str(repo), "--no-run-tests"])
    out = capsys.readouterr().out
    assert code == 0
    assert "1 条已守卫" in out and "1 条待补守卫" in out


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
