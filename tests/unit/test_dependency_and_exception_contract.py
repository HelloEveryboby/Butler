"""依赖声明与核心链路异常处理的回归护栏。"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CORE_EXCEPTION_PATHS = (
    "butler/core/agent_runtime",
    "butler/core/memory",
    "butler/memory",
    "butler/workflow",
    "butler/core/system/storage_hub",
    "package/core_utils/health_monitor.py",
)


def test_audioop_lts_declared_for_python_313():
    """Python 3.13 移除 audioop，audio/all 与 requirements 需显式补齐。"""
    pyproject_text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    tomllib = pytest.importorskip("tomllib")
    data = tomllib.loads(pyproject_text)
    optional = data["project"]["optional-dependencies"]
    for extra in ("audio", "all"):
        deps = optional[extra]
        assert any(dep.startswith("audioop-lts") and "3.13" in dep for dep in deps), extra
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert any(
        line.startswith("audioop-lts") and "3.13" in line
        for line in requirements.splitlines()
    )


def test_core_paths_have_no_silent_or_bare_exception_handler():
    """核心链路不得再用裸 except 或 pass-only 吞掉异常。"""
    offenders = []
    for rel in CORE_EXCEPTION_PATHS:
        path = ROOT / rel
        files = sorted(path.rglob("*.py")) if path.is_dir() else [path]
        for file in files:
            tree = ast.parse(file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.ExceptHandler):
                    continue
                if node.type is None:
                    offenders.append(f"{file.relative_to(ROOT)}:{node.lineno} bare except")
                elif len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                    offenders.append(f"{file.relative_to(ROOT)}:{node.lineno} pass-only except")
    assert not offenders, "\n".join(offenders)


def test_core_and_api_dependency_extras_declared():
    """核心配置依赖 pydantic，API 测试依赖 fastapi/httpx，需在元数据声明。"""
    tomllib = pytest.importorskip("tomllib")
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    deps = data["project"]["dependencies"]
    optional = data["project"]["optional-dependencies"]
    assert any(dep.lower().startswith("pydantic") for dep in deps)
    assert any(dep.lower().startswith("pydantic") for dep in optional["core"])
    for name in ("fastapi", "uvicorn", "httpx"):
        assert any(dep.lower().startswith(name) for dep in optional["api"]), name


def test_butler_tree_has_no_bare_except():
    """butler 主包内不得再出现裸 except，避免吞掉 KeyboardInterrupt/SystemExit。"""
    offenders = []
    for file in sorted((ROOT / "butler").rglob("*.py")):
        tree = ast.parse(file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.type is None:
                offenders.append(f"{file.relative_to(ROOT)}:{node.lineno}")
    assert not offenders, "\n".join(offenders)


def test_requirements_covers_declared_default_dependencies():
    """requirements.txt 传统安装清单应覆盖 pyproject 的默认依赖。"""
    tomllib = pytest.importorskip("tomllib")
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    def normalize(spec: str) -> str:
        name = spec.split("#", 1)[0].strip()
        name = re.split(r"[<>=;!~\[]", name, maxsplit=1)[0]
        return name.strip().lower().replace("_", "-")

    requirements = {
        normalize(line)
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    missing = [
        dep for dep in data["project"]["dependencies"] if normalize(dep) not in requirements
    ]
    assert not missing, f"requirements.txt missing default deps: {missing}"
