"""依赖契约测试（第 11 轮 P1-1）。

守护 requirements.txt / pyproject.toml 默认依赖 / extras / 锁文件 四者一致，
防止依赖再次漂移、重复与僵尸依赖回流。

对应整改方案：docs/REMAINING_PLAN.md -> P1-1。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check_dependency_contract.py"


def _load_contract_module():
    spec = importlib.util.spec_from_file_location("check_dependency_contract", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


contract = _load_contract_module()


def test_requirements_mirror_pyproject_defaults():
    """requirements.txt 必须与 [project].dependencies 严格一致。"""
    reqs = contract.read_requirements(ROOT / "requirements.txt")
    defaults, _extras = contract.parse_pyproject(ROOT / "pyproject.toml")

    req_map = {r[0]: (r[1], r[2]) for r in reqs}
    def_map = {d[0]: (d[1], d[2]) for d in defaults}

    assert req_map == def_map, (
        "requirements.txt 与 pyproject.toml 默认依赖漂移：\n"
        f"  仅 requirements: {sorted(set(req_map) - set(def_map))}\n"
        f"  仅 pyproject:    {sorted(set(def_map) - set(req_map))}\n"
        f"  spec 不一致:     "
        f"{[n for n in set(req_map) & set(def_map) if req_map[n] != def_map[n]]}"
    )


def test_requirements_no_duplicates():
    reqs = contract.read_requirements(ROOT / "requirements.txt")
    names = [r[0] for r in reqs]
    dup = sorted({n for n in names if names.count(n) > 1})
    assert not dup, f"requirements.txt 存在重复条目: {dup}"


def test_all_extra_is_union_of_defaults_and_extras():
    """extras.all 必须等于 默认依赖 ∪ 其余 extras（补齐遗漏、剔除多余）。"""
    defaults, extras = contract.parse_pyproject(ROOT / "pyproject.toml")
    all_names = {d[0] for d in extras.get("all", [])}
    union = {d[0] for d in defaults}
    for key, items in extras.items():
        if key != "all":
            union |= {i[0] for i in items}

    assert all_names == union, (
        "extras.all 与「默认 ∪ 其余 extras」不一致：\n"
        f"  缺少: {sorted(union - all_names)}\n"
        f"  多余: {sorted(all_names - union)}"
    )


def test_no_zombie_default_dependencies():
    """默认依赖（主安装路径）不允许出现零引用僵尸依赖。"""
    defaults, _ = contract.parse_pyproject(ROOT / "pyproject.toml")
    imports = contract.iter_import_names()
    blob = contract.iter_dynamic_text()

    zombies = [
        dist
        for dist, _, _ in defaults
        if dist not in contract.ZOMBIE_ALLOWLIST
        and not contract.is_referenced(dist, imports, blob)
    ]
    assert not zombies, (
        f"默认依赖中存在零引用僵尸依赖: {sorted(zombies)}。"
        "请移入 extras、删除，或在 scripts/check_dependency_contract.py 的 "
        "ZOMBIE_ALLOWLIST 中登记并注明原因。"
    )


def test_zombie_allowlist_entries_have_reasons():
    bad = [d for d, reason in contract.ZOMBIE_ALLOWLIST.items() if not reason.strip()]
    assert not bad, f"ZOMBIE_ALLOWLIST 缺少原因说明: {bad}"


def test_lockfile_covers_defaults():
    """若提交了锁文件，必须覆盖全部默认依赖（防止锁文件过期）。"""
    result = contract.check_lockfile(
        contract.parse_pyproject(ROOT / "pyproject.toml")[0], []
    )
    if not result["present"]:
        pytest.skip("尚未生成 uv.lock（`uv lock` 生成后本用例自动启用）")
    assert not result["missing"], f"uv.lock 未覆盖默认依赖: {sorted(result['missing'])}"
