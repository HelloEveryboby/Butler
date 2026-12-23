#!/usr/bin/env python3
"""Butler 统一命令入口调度器 (Cross-platform front door).

用法 (通常经由 ``bin/butler`` / ``bin/butler.bat`` 或安装器注册的 ``butler`` 命令):
    butler                    # 默认进入 TUI 交互界面
    butler start / doctor ... # 界面与管理命令 -> python -m butler
    butler crawl / email ...  # 功能型命令      -> butler_cli.py

设计目标: 用户只需要记住 ``butler`` 一个词，不再需要分辨
``butler.py`` / ``butler_cli.py`` / ``python -m butler`` 该用哪个。
"""

import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent


def main() -> None:
    argv = sys.argv[1:]

    # 所有命令统一交给 `python -m butler`；功能型子命令由 __main__ 内部转交
    # butler_cli，避免这里再维护一份命令白名单。
    target = [sys.executable, "-m", "butler", *argv]

    # 保证 butler 包 / package 包可被导入
    import os

    env = dict(os.environ)
    # 子进程固定 cwd=仓库根，但用户真正所在的项目目录要带过去：
    # 子代理的项目级定义（.butler/agents、.claude/agents）按它解析。
    env.setdefault("BUTLER_INVOKE_CWD", os.getcwd())
    pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(PROJECT_ROOT) + (os.pathsep + pp if pp else "")

    sys.exit(subprocess.call(target, cwd=str(PROJECT_ROOT), env=env))


if __name__ == "__main__":
    main()
