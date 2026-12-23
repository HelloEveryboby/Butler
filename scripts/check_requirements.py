#!/usr/bin/env python3
"""依赖契约检查：requirements.txt 与 pyproject.toml 必须互相认识。

为什么需要这个脚本
------------------
依赖漂移是静默的：某个包从 requirements.txt 删掉，但代码还在 import，只有用户装完
才发现跑不起来；反过来，某个包只活在 requirements.txt 里、pyproject 完全没提，
`pip install butler` 出来的环境就是缺功能的，而 CI 用的是 requirements，永远发现不了。

三条规则
--------
1. requirements.txt 里不能有重复包名（大小写、`-`/`_`/`.` 视为同一个）。
2. pyproject 的默认依赖必须全部出现在 requirements.txt 里——否则 CI 装的和用户装的不一样。
3. requirements.txt 的每一项都必须能在 pyproject 找到归属：
   要么在默认依赖里，要么在某个 extras 里。找不到 = 孤儿依赖，必须补 extras 或删除。

退出码 0 表示通过；1 表示有待修项。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parents[1]


def base_name(spec: str) -> str:
    """`uvicorn[standard]>=0.30 ; python_version>'3.8'  # 注释` → `uvicorn`"""
    raw = spec.split("#")[0].strip()
    raw = re.split(r"[<>=!~;\[ ]", raw)[0].strip()
    return re.sub(r"[-_.]+", "-", raw).lower()


def read_requirements(path: Path) -> list[str]:
    names: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.split("#")[0].strip():
            continue
        if line.strip().startswith("-"):
            continue  # -r / -e 之类指令行
        name = base_name(line)
        if name:
            names.append(name)
    return names


def read_pyproject(path: Path) -> tuple[set[str], dict[str, set[str]]]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    project = data["project"]
    default = {base_name(x) for x in project.get("dependencies", [])}
    extras = {
        key: {base_name(x) for x in items}
        for key, items in project.get("optional-dependencies", {}).items()
    }
    return default, extras


def check(root: Path | None = None) -> list[str]:
    """返回问题列表，空列表 = 通过。"""
    root = root or ROOT
    problems: list[str] = []

    req_names = read_requirements(root / "requirements.txt")
    default, extras = read_pyproject(root / "pyproject.toml")

    # 规则 1：重复
    seen: set[str] = set()
    for name in req_names:
        if name in seen:
            problems.append(f"requirements.txt 重复声明：{name}")
        seen.add(name)

    # 规则 2：默认依赖必须覆盖
    for name in sorted(default - set(req_names)):
        problems.append(
            f"pyproject 默认依赖 `{name}` 不在 requirements.txt 里："
            f"CI 装的依赖和用户 `pip install .` 装的不一致"
        )

    # 规则 3：不许有孤儿
    in_any_extra: set[str] = set().union(*extras.values()) if extras else set()
    for name in sorted(set(req_names) - default - in_any_extra):
        problems.append(
            f"孤儿依赖 `{name}`：requirements.txt 有，但 pyproject 的默认依赖和 extras 都没提，"
            f"请补到对应 extras 或删除"
        )

    return problems


def main() -> int:
    problems = check()
    if problems:
        print(f"依赖契约检查失败（{len(problems)} 项）：\n")
        for item in problems:
            print(f"  - {item}")
        return 1
    default, extras = read_pyproject(ROOT / "pyproject.toml")
    total = sum(len(v) for v in extras.values())
    print(
        f"依赖契约通过：默认 {len(default)} 个，extras {len(extras)} 组共 {total} 条，无重复、无孤儿"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
