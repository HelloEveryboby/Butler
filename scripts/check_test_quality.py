#!/usr/bin/env python3
"""测试质量守护：防止「假测试」混进 CI。

背景
----
`verification/` 里曾经有 14 个 `verify_*.py`：它们有 `__main__`、会跑、会打印，
但一个断言都没有，永远不会失败。混在真正会红的测试旁边，等于虚报了测试覆盖。

三条规则
--------
R1  `test_*.py` / `*_test.py` 必须真的能被 pytest 收集：至少有一个 `test_*` 函数，
    或一个继承 `unittest.TestCase` 且方法名以 `test_` 开头的类。
R2  `verification/` 根目录不允许出现 `verify_*.py`，人工脚本一律放 `verification/manual/`。
R3  `verification/manual/` 下不允许定义 `test_*` 函数，避免被人误当测试跑。

退出码：0 通过，1 违规。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCAN_ROOTS = ("tests", "verification")
MANUAL_DIR = Path("verification") / "manual"


def _is_test_file(path: Path) -> bool:
    return path.name.startswith("test_") or path.name.endswith("_test.py")


def _count_collectables(tree: ast.Module) -> int:
    """粗略统计 pytest 能收集到的用例数（函数 + 类里的 test_ 方法）。"""
    count = 0
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
            "test_"
        ):
            count += 1
        # pytest 风格（class TestXxx: 不继承 TestCase）和 unittest 风格（继承 TestCase，
        # 类名不限）都要认
        if isinstance(node, ast.ClassDef):
            bases = {ast.unparse(b).split(".")[-1] for b in node.bases}
            if node.name.startswith("Test") or "TestCase" in bases:
                count += sum(
                    1
                    for child in node.body
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and child.name.startswith("test_")
                )
    return count


def check(root: Path) -> list[str]:
    problems: list[str] = []

    for scan_root in SCAN_ROOTS:
        base = root / scan_root
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            rel = path.relative_to(root)
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError as exc:
                problems.append(f"{rel}: 语法错误，无法解析（{exc.msg}）")
                continue

            in_manual = MANUAL_DIR in rel.parents

            # R1：命名成 test_ 就必须有可收集用例
            if _is_test_file(path) and not in_manual and _count_collectables(tree) == 0:
                problems.append(
                    f"{rel}: 文件名是测试但没有任何 test_ 用例，pytest 收集不到——"
                    "要么补断言写成真测试，要么改名并移到 verification/manual/"
                )

            # R2：verification 根目录不许有 verify_*.py
            if path.parent == base and path.name.startswith("verify_"):
                problems.append(
                    f"{rel}: 人工验证脚本不能放在 verification/ 根目录，请移到 verification/manual/"
                )

            # R3：manual 目录里不许定义 test_
            if in_manual and _count_collectables(tree) > 0:
                problems.append(
                    f"{rel}: 人工脚本目录里出现了 test_ 用例，会被误认为自动测试，请移出 manual/"
                )

    return problems


def main() -> int:
    problems = check(REPO_ROOT)
    if problems:
        print("测试质量检查未通过：")
        for item in problems:
            print(f"  - {item}")
        return 1
    print("测试质量检查通过：没有发现假测试或放错位置的人工脚本。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
