"""依赖契约：requirements.txt 与 pyproject.toml 不能各说各话。

这组测试守的是「装出来的环境」——它坏了不会让任何功能测试变红，
只会让用户装完之后跑不起来，属于最难查的一类问题。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.check_requirements import base_name, check  # noqa: E402


def test_repository_contract_holds():
    """当前仓库本身必须通过：默认依赖全覆盖、无重复、无孤儿。"""
    problems = check()
    assert problems == [], "依赖契约被破坏：\n" + "\n".join(problems)


def test_base_name_normalizes_common_spellings():
    assert base_name("uvicorn[standard]>=0.30") == "uvicorn"
    assert base_name("python_dateutil") == "python-dateutil"
    assert base_name("PyYAML  # 配置") == "pyyaml"
    assert base_name("audioop-lts; python_version >= '3.13'") == "audioop-lts"
    assert base_name("  ") == ""


def _write(tmp_path: Path, req: str, pyproject: str) -> Path:
    (tmp_path / "requirements.txt").write_text(req, encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(pyproject, encoding="utf-8")
    return tmp_path


def test_detects_duplicate(tmp_path):
    root = _write(
        tmp_path,
        "fastapi\nfastapi\n",
        '[project]\nname="x"\ndependencies=["fastapi"]\n',
    )
    problems = check(root)
    assert any("重复" in p for p in problems)


def test_detects_default_dependency_missing_from_requirements(tmp_path):
    root = _write(
        tmp_path,
        "textual\n",
        '[project]\nname="x"\ndependencies=["textual","rich"]\n',
    )
    problems = check(root)
    assert any("rich" in p and "不在 requirements" in p for p in problems)


def test_detects_orphan_requirement(tmp_path):
    root = _write(
        tmp_path,
        "textual\nghostpkg\n",
        '[project]\nname="x"\ndependencies=["textual"]\n',
    )
    problems = check(root)
    assert any("ghostpkg" in p and "孤儿" in p for p in problems)


def test_extra_membership_satisfies_orphan_rule(tmp_path):
    """落在某个 extras 里的包不算孤儿——requirements 是全功能开发清单。"""
    root = _write(
        tmp_path,
        "textual\npygame\n",
        '[project]\nname="x"\ndependencies=["textual"]\n'
        '[project.optional-dependencies]\naudio=["pygame"]\n',
    )
    assert check(root) == []
