#!/usr/bin/env python3
"""scripts/check_dependency_contract.py

第 11 轮（依赖收口）静态护栏：
保证 requirements.txt / pyproject.toml / 锁文件 / extras 四者一致，防止再次漂移。

检查项：
1. requirements.txt 无重复条目（按规范化发行名去重）。
2. requirements.txt 与 pyproject.toml [project].dependencies 严格一致（双向无差集、spec 相同）。
3. pyproject.toml extras 的 `all` 等于「默认依赖 ∪ 其余 extras」的并集（补齐遗漏）。
4. 主安装路径（默认依赖）无僵尸依赖：每个发行包在 butler/ + package/ 中
   至少存在一处静态导入或动态加载（importlib / __import__ / 字符串模块名）引用；
   例外必须写进 ZOMBIE_ALLOWLIST 并注明原因。
5. 若仓库根存在锁文件（uv.lock），校验其生成的包集合覆盖默认依赖（防锁文件过期漏包）。

用法：
    python3 scripts/check_dependency_contract.py          # 检查，失败退出码 1
    python3 scripts/check_dependency_contract.py --json   # 输出机器可读结果

设计原则（与 docs/REMAINING_PLAN.md P1-1 对齐）：
- pyproject.toml 的 extras 是可选功能分组的唯一来源；
- requirements.txt 是默认安装清单的镜像，禁止手工增删；
- 待复核（僵尸）依赖要么归入 extras，要么确认零引用后整体删除。
"""

from __future__ import annotations

import ast
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCAN_DIRS = ("butler", "package")

# 发行名 -> 需要额外扫描的顶层导入名（用于僵尸依赖判定）
DIST_IMPORT_ALIASES: dict[str, tuple[str, ...]] = {
    "audioop-lts": ("audioop",),
    "baidu-aip": ("aip",),
    "beautifulsoup4": ("bs4",),
    "edge-tts": ("edge_tts",),
    "opencv-python": ("cv2",),
    "pillow": ("PIL",),
    "pycryptodome": ("Crypto",),
    "pygments": ("pygments",),
    "pymupdf": ("fitz", "pymupdf"),
    "python-dateutil": ("dateutil",),
    "python-docx": ("docx",),
    "python-dotenv": ("dotenv",),
    "python-pptx": ("pptx",),
    "pyyaml": ("yaml",),
    "requests-toolbelt": ("requests_toolbelt",),
    "rtf-converter": ("rtf_converter",),
    "scikit-learn": ("sklearn",),
    "uvicorn": ("uvicorn",),
    "webdriver-manager": ("webdriver_manager",),
    "audioop": ("audioop",),
}

# 零引用但保留在默认依赖中的例外（必须写明原因；只许减少不许增加）
ZOMBIE_ALLOWLIST: dict[str, str] = {
    # audioop-lts 是 stdlib audioop 在 3.13+ 的替代实现，通过 `import audioop` 间接引用；
    # alias 已覆盖，保留此条仅为示例格式：
    # "example-dist": "原因说明",
}

SEMVER_RE = re.compile(r"^([A-Za-z0-9_.\-]+)\s*(\[[^\]]*\])?\s*(.*)$")


def normalize_name(name: str) -> str:
    return name.strip().lower().replace("_", "-").replace(".", "-")


def parse_requirement(raw: str) -> tuple[str, str, str]:
    """返回 (规范化名, spec, marker)。"""
    raw = re.sub(r"\s*#.*$", "", raw.strip())
    if not raw:
        return ("", "", "")
    m = SEMVER_RE.match(raw)
    if not m:
        raise ValueError(f"无法解析依赖条目: {raw!r}")
    name, _extras, rest = m.groups()
    rest = (rest or "").strip()
    marker = ""
    if ";" in rest:
        rest, marker = rest.split(";", 1)
    return (normalize_name(name), rest.strip(), marker.strip())


def read_requirements(path: Path) -> list[tuple[str, str, str, str]]:
    """返回 [(规范化名, spec, marker, 原始行)]，跳过注释与空行。"""
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        name, spec, marker = parse_requirement(stripped)
        out.append((name, spec, marker, stripped))
    return out


def parse_pyproject(path: Path) -> tuple[list[tuple[str, str, str]], dict[str, list[tuple[str, str, str]]]]:
    """返回 (默认依赖, extras 映射)。使用正则解析，避免引入 tomllib 之外的依赖差异。"""
    text = path.read_text(encoding="utf-8")
    dep_block = re.search(r"^dependencies = \[(.*?)\n\]", text, re.S | re.M)
    if not dep_block:
        raise ValueError("pyproject.toml 缺少 [project].dependencies")
    defaults = [parse_requirement(x) for x in re.findall(r'"([^"]+)"', dep_block.group(1))]

    extras: dict[str, list[tuple[str, str, str]]] = {}
    extra_block = re.search(
        r"^\[project\.optional-dependencies\]\n(.*?)(?=^\[)", text, re.S | re.M
    )
    if not extra_block:
        raise ValueError("pyproject.toml 缺少 [project.optional-dependencies]")
    for name, body in re.findall(r"^([A-Za-z0-9_\-]+) = \[(.*?)\n\]", extra_block.group(1), re.S | re.M):
        extras[name] = [parse_requirement(x) for x in re.findall(r'"([^"]+)"', body)]
    return defaults, extras


def iter_import_names() -> Counter[str]:
    """统计 butler/ + package/ 的顶层导入名（静态 import）。"""
    counter: Counter[str] = Counter()
    for base in SCAN_DIRS:
        root = ROOT / base
        if not root.exists():
            continue
        for py in root.rglob("*.py"):
            if any(p in py.parts for p in (".venv", "venv", "build", "__pycache__")):
                continue
            try:
                tree = ast.parse(py.read_text(encoding="utf-8", errors="ignore"))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        counter[alias.name.split(".")[0]] += 1
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    counter[node.module.split(".")[0]] += 1
    return counter


def iter_dynamic_text() -> str:
    """拼接 butler/ + package/ 全部文本，用于 importlib / __import__ / 字符串引用检测。"""
    chunks: list[str] = []
    for base in SCAN_DIRS:
        root = ROOT / base
        if not root.exists():
            continue
        for py in root.rglob("*.py"):
            if any(p in py.parts for p in (".venv", "venv", "build", "__pycache__")):
                continue
            try:
                chunks.append(py.read_text(encoding="utf-8", errors="ignore"))
            except OSError:
                continue
    return "\n".join(chunks)


def is_referenced(dist: str, imports: Counter[str], blob: str) -> bool:
    names = DIST_IMPORT_ALIASES.get(dist, (dist,))
    for n in names:
        if imports.get(n, 0) > 0:
            return True
        # 动态加载 / 字符串引用（importlib.import_module("x"), __import__("x") 等）
        if f'"{n}"' in blob or f"'{n}'" in blob:
            return True
        if re.search(rf"\bimport_module\(\s*['\"]{re.escape(n)}\b", blob):
            return True
    return False


def check_lockfile(defaults: list[tuple[str, str, str]], errors: list[str]) -> dict:
    """若存在 uv.lock 则校验默认依赖被锁定覆盖。"""
    lock = ROOT / "uv.lock"
    result = {"present": lock.exists(), "checked": False, "missing": []}
    if not lock.exists():
        return result
    text = lock.read_text(encoding="utf-8", errors="ignore")
    locked = {normalize_name(n) for n in re.findall(r'^name = "([^"]+)"', text, re.M)}
    missing = [d for d, _, _ in defaults if d not in locked and d != "audioop-lts"]
    result["checked"] = True
    result["missing"] = missing
    if missing:
        errors.append(f"uv.lock 未覆盖默认依赖（锁文件过期？请运行 `uv lock`）: {sorted(missing)}")
    return result


def run_checks() -> dict:
    errors: list[str] = []
    warnings: list[str] = []

    req_path = ROOT / "requirements.txt"
    py_path = ROOT / "pyproject.toml"
    reqs = read_requirements(req_path)
    defaults, extras = parse_pyproject(py_path)

    # 1. requirements.txt 无重复
    dup = [k for k, v in Counter(r[0] for r in reqs).items() if v > 1]
    if dup:
        errors.append(f"requirements.txt 存在重复条目: {sorted(dup)}")

    # 2. requirements.txt == 默认依赖（双向、spec 一致）
    req_map = {r[0]: (r[1], r[2]) for r in reqs}
    def_map = {d[0]: (d[1], d[2]) for d in defaults}
    only_req = sorted(set(req_map) - set(def_map))
    only_def = sorted(set(def_map) - set(req_map))
    if only_req:
        errors.append(f"requirements.txt 有而默认依赖没有（应移入 extras 或删除）: {only_req}")
    if only_def:
        errors.append(f"默认依赖有而 requirements.txt 没有（requirements.txt 应镜像默认依赖）: {only_def}")
    for name in sorted(set(req_map) & set(def_map)):
        if req_map[name] != def_map[name]:
            errors.append(
                f"依赖 spec/marker 不一致: {name} requirements={req_map[name]} pyproject={def_map[name]}"
            )

    # 3. `all` extra == 默认依赖 ∪ 其余 extras
    all_names = {d[0] for d in extras.get("all", [])}
    union = {d[0] for d in defaults}
    for key, items in extras.items():
        if key == "all":
            continue
        union |= {i[0] for i in items}
    missing_all = sorted(union - all_names)
    extra_all = sorted(all_names - union)
    if missing_all:
        errors.append(f"extras.all 缺少以下依赖（应为默认 ∪ 其余 extras 的并集）: {missing_all}")
    if extra_all:
        errors.append(f"extras.all 含有不在默认/其余 extras 中的依赖: {extra_all}")

    # 4. 主安装路径无僵尸依赖
    imports = iter_import_names()
    blob = iter_dynamic_text()
    zombies = []
    for dist, _, _ in defaults:
        if dist in ZOMBIE_ALLOWLIST:
            continue
        if not is_referenced(dist, imports, blob):
            zombies.append(dist)
    if zombies:
        errors.append(
            "默认依赖中存在零引用（僵尸）依赖，请移入 extras、删除或加入 ZOMBIE_ALLOWLIST 并注明原因: "
            f"{sorted(zombies)}"
        )
    for dist, reason in ZOMBIE_ALLOWLIST.items():
        if not reason.strip():
            errors.append(f"ZOMBIE_ALLOWLIST 的 {dist} 缺少原因说明")

    # 5. 锁文件一致性
    lock_result = check_lockfile(defaults, errors)

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "requirements": len(reqs),
            "defaults": len(defaults),
            "extras": sorted(extras),
            "zombie_allowlist": sorted(ZOMBIE_ALLOWLIST),
        },
        "lockfile": lock_result,
    }


def main(argv: list[str]) -> int:
    result = run_checks()
    if "--json" in argv:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("依赖契约检查 (requirements / pyproject / extras / lockfile)")
        print(f"  requirements 条目: {result['stats']['requirements']}")
        print(f"  默认依赖条目:     {result['stats']['defaults']}")
        print(f"  extras 分组:      {', '.join(result['stats']['extras'])}")
        print(f"  锁文件:           {'存在' if result['lockfile']['present'] else '缺失（建议 uv lock）'}")
        if result["errors"]:
            print("\n[FAIL]")
            for e in result["errors"]:
                print(f"  - {e}")
        else:
            print("\n[OK] 依赖契约一致")
        for w in result["warnings"]:
            print(f"  [warn] {w}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
