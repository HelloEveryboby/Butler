#!/usr/bin/env python3
"""安装 Butler 的 git 钩子。

装两类钩子：

* 上下文预热（``post-merge`` / ``post-checkout``）：代码一落到工作区，就重建仓库
  上下文预热包，不用让 AI agent 每次从头认识仓库；
* 踩坑闸门（``commit-msg``）：``fix(...)`` 类型提交必须带 ``Pitfall: <id>`` 或
  ``Pitfall: none - 原因``，由 ``scripts/check_pitfalls.py --check-commit-msg`` 判定，
  详见 ``docs/PITFALLS.md``。

用法：
    python3 scripts/install_git_hooks.py          # 安装
    python3 scripts/install_git_hooks.py --check  # 只看状态
    python3 scripts/install_git_hooks.py --uninstall
"""

from __future__ import annotations

import argparse
import stat
import sys
from pathlib import Path

MARKER = "# butler-context-pack"
HOOK_BODY = f"""#!/bin/sh
{MARKER}
# 由 scripts/install_git_hooks.py 写入；删掉这段即恢复原样。
python3 -m butler.core.agent_runtime.repo_context --rebuild >/dev/null 2>&1 || true
exit 0
"""

PITFALL_MARKER = "# butler-pitfall-gate"
PITFALL_HOOK_NAME = "commit-msg"
PITFALL_HOOK_BODY = f"""#!/bin/sh
{PITFALL_MARKER}
# 由 scripts/install_git_hooks.py 写入；删掉这段即恢复原样。
# fix 类提交必须带 Pitfall: <id>（已守卫）或 Pitfall: none - 原因，说明见 docs/PITFALLS.md。
repo_root="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
if [ -f "$repo_root/scripts/check_pitfalls.py" ]; then
  python3 "$repo_root/scripts/check_pitfalls.py" --check-commit-msg "$1" --repo "$repo_root" || exit 1
fi
exit 0
"""

HOOK_NAMES = ("post-merge", "post-checkout", PITFALL_HOOK_NAME)
# 钩子名 -> (标记行, 内容)
HOOK_SPECS = {
    "post-merge": (MARKER, HOOK_BODY),
    "post-checkout": (MARKER, HOOK_BODY),
    PITFALL_HOOK_NAME: (PITFALL_MARKER, PITFALL_HOOK_BODY),
}


def hooks_dir(repo: Path) -> Path:
    git_path = repo / ".git"
    if git_path.is_file():  # worktree / submodule：.git 是个文件
        text = git_path.read_text(encoding="utf-8", errors="ignore").strip()
        if text.startswith("gitdir:"):
            return Path(text.split(":", 1)[1].strip()) / "hooks"
    return git_path / "hooks"


def install(repo: Path) -> list[str]:
    target = hooks_dir(repo)
    target.mkdir(parents=True, exist_ok=True)
    done = []
    for name in HOOK_NAMES:
        marker, body = HOOK_SPECS[name]
        path = target / name
        if path.exists():
            existing = path.read_text(encoding="utf-8", errors="ignore")
            if marker not in existing:
                # 已有用户自己的钩子：不覆盖，只提示
                print(f"[skip] {name} 已存在且不是我们写的，未改动：{path}")
                continue
        path.write_text(body, encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        done.append(str(path))
    return done


def uninstall(repo: Path) -> list[str]:
    removed = []
    target = hooks_dir(repo)
    for name in HOOK_NAMES:
        marker, _ = HOOK_SPECS[name]
        path = target / name
        if not path.exists():
            continue
        if marker in path.read_text(encoding="utf-8", errors="ignore"):
            path.unlink()
            removed.append(str(path))
    return removed


def status(repo: Path) -> dict[str, bool]:
    result = {}
    target = hooks_dir(repo)
    for name in HOOK_NAMES:
        marker, _ = HOOK_SPECS[name]
        path = target / name
        result[name] = path.exists() and marker in path.read_text(encoding="utf-8", errors="ignore")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="安装 Butler 上下文预热与踩坑闸门钩子")
    parser.add_argument("--repo", default=".", help="仓库根目录，默认当前目录")
    parser.add_argument("--check", action="store_true", help="只查看状态")
    parser.add_argument("--uninstall", action="store_true", help="卸载")
    args = parser.parse_args(argv)

    repo = Path(args.repo).resolve()
    if not (repo / ".git").exists():
        print(f"[error] {repo} 不是 git 仓库")
        return 1

    if args.check:
        for name, ok in status(repo).items():
            print(f"{'[ok]  ' if ok else '[miss]'} {name}")
        return 0

    if args.uninstall:
        for path in uninstall(repo):
            print(f"[removed] {path}")
        return 0

    done = install(repo)
    for path in done:
        print(f"[installed] {path}")
    if not done:
        print("[info] 没有安装新钩子")
    # 装完立即跑一次，保证首次启动就有包可用
    try:
        sys.path.insert(0, str(repo))
        from butler.core.agent_runtime.repo_context import load

        _, state = load(repo, force=True)
        print(f"[pack] {state.path} chars={state.chars}")
    except Exception as exc:  # 装钩子不该因为包生成失败而失败
        print(f"[warn] 预热包生成失败：{exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
