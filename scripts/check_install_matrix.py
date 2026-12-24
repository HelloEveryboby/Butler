#!/usr/bin/env python3
"""安装矩阵：逐个 extras 建干净虚拟环境，验证「真的装得上、真的能启动」。

为什么需要它
------------
`pip install ".[api]"` 能不能装上，和单测跑不跑得通是两件事：
- 某个 extras 里放了一个需要系统头文件才能编译的包（典型：pyaudio 要 portaudio.h），
  在开发机上装着系统库所以看不出来，用户全新环境一装就崩。
- 某个 extras 里的包名写错、版本冲突（uvicorn vs uvicorn[standard] 这类），
  只有在干净环境里才会暴露。

这个脚本对 pyproject 里声明的每个 extras 单独开一个 venv，装完跑 `butler --help`，
用退出码汇总结果。耗时较长（每个组合 1-2 分钟），不进 CI，作为发布前检查用。

用法
----
    python3 scripts/check_install_matrix.py                  # 全部
    python3 scripts/check_install_matrix.py --only audio     # 只查一个
    python3 scripts/check_install_matrix.py --list           # 列出 extras
    python3 scripts/check_install_matrix.py --keep           # 保留 venv 目录便于排查

退出码：0 全部通过，1 有失败。
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = REPO_ROOT / "pyproject.toml"

# 已知需要系统库的包 → 缺失时的修复建议
SYSTEM_DEPS_HINTS = {
    "pyaudio": (
        "pyaudio 只能从源码编译，需要 PortAudio 头文件：\n"
        "    Debian/Ubuntu: sudo apt-get install -y portaudio19-dev\n"
        "    macOS:         brew install portaudio\n"
        "    Fedora:        sudo dnf install portaudio-devel"
    ),
    "pygame": "pygame 一般有 wheel；若报 SDL 相关错误，装 libsdl2-dev。",
    "tkinterdnd2": "tkinterdnd2 依赖系统 Tk，Debian/Ubuntu 需 sudo apt-get install python3-tk。",
}


def load_extras() -> dict[str, list[str]]:
    """读取 pyproject 的 optional-dependencies。"""
    try:
        import tomllib
    except ModuleNotFoundError:  # py<3.11
        import tomli as tomllib  # type: ignore[no-redef]

    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    return data.get("project", {}).get("optional-dependencies", {})


def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=900, **kwargs)


def check_one(extras_name: str | None, workdir: Path, keep: bool) -> dict:
    """在独立 venv 里安装并启动。extras_name=None 表示只装默认依赖。"""
    label = extras_name or "default"
    venv = workdir / f"venv-{label}"
    started = time.time()
    result = {"target": label, "ok": False, "seconds": 0.0, "stage": "", "detail": ""}

    try:
        step = run([sys.executable, "-m", "venv", str(venv)])
        if step.returncode != 0:
            result.update(stage="create-venv", detail=step.stderr[-800:])
            return result

        py = venv / "bin" / "python"
        if not py.exists():
            py = venv / "Scripts" / "python.exe"

        spec = "." if extras_name is None else f".[{extras_name}]"
        step = run([str(py), "-m", "pip", "install", "--upgrade", "pip", "-q"])
        step = run([str(py), "-m", "pip", "install", "-q", spec], cwd=str(REPO_ROOT))
        if step.returncode != 0:
            err = (step.stderr or "") + (step.stdout or "")
            hint = ""
            for pkg, text in SYSTEM_DEPS_HINTS.items():
                if pkg.lower() in err.lower():
                    hint = "\n" + text
                    break
            result.update(stage="install", detail=err[-1200:] + hint)
            return result

        step = run([str(py), "-m", "butler", "--help"], cwd=str(REPO_ROOT))
        if step.returncode != 0:
            result.update(
                stage="startup",
                detail=(step.stderr or step.stdout or "")[-1200:],
            )
            return result

        result["ok"] = True
        return result
    except subprocess.TimeoutExpired:
        result.update(stage="timeout", detail="单步超过 900 秒")
        return result
    finally:
        result["seconds"] = round(time.time() - started, 1)
        if not keep and venv.exists():
            shutil.rmtree(venv, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Butler 安装矩阵检查")
    parser.add_argument("--only", action="append", default=[], help="只检查指定 extras（可多次）")
    parser.add_argument("--list", action="store_true", help="列出所有 extras 后退出")
    parser.add_argument("--keep", action="store_true", help="保留 venv 目录")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    args = parser.parse_args()

    extras = load_extras()
    if args.list:
        print("default（不含 extras）")
        for name, packages in sorted(extras.items()):
            print(f"{name:12} {len(packages):2} 个包")
        return 0

    targets: list[str | None] = [None]
    if args.only:
        unknown = [x for x in args.only if x not in extras]
        if unknown:
            print(f"未知 extras: {', '.join(unknown)}；可用: {', '.join(sorted(extras))}")
            return 1
        targets = list(args.only)
    else:
        targets += [name for name in ("api", "audio", "office") if name in extras]

    results = []
    with tempfile.TemporaryDirectory(prefix="butler-install-matrix-") as tmp:
        workdir = Path(tmp)
        for name in targets:
            label = name or "default"
            print(f"-- {label}: 安装中 --", flush=True)
            res = check_one(name, workdir, args.keep)
            results.append(res)
            status = "ok  " if res["ok"] else "FAIL"
            print(f"  [{status}] {label}: {res['seconds']}s {res['stage']}".rstrip(), flush=True)

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))

    failed = [r for r in results if not r["ok"]]
    print("\n== 矩阵结果 ==")
    for r in results:
        print(f"  {r['target']:10} {'PASS' if r['ok'] else 'FAIL (' + r['stage'] + ')'}")
    print(f"PASS={len(results) - len(failed)} FAIL={len(failed)}")

    if failed:
        print("\n失败详情：")
        for r in failed:
            print(f"\n--- {r['target']} @ {r['stage']} ---")
            print(r["detail"].strip() or "（无输出）")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
