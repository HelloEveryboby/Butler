#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""demo_git_inner.py —— 按 Butler 的真实用法走一遍：快照 → 看变更 → 只撤一个文件 → 整体回滚。

跑法：
    python3 scripts/demo_git_inner.py
结尾会用真 git 验收同一个仓库（fsck / status / log），证明这套内核写出来的东西 git 认。
"""

import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
sys.path.insert(0, REPO_ROOT)

from butler.core.git_inner import NothingToCommit, Repo  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME="Butler", GIT_AUTHOR_EMAIL="butler@local",
           GIT_COMMITTER_NAME="Butler", GIT_COMMITTER_EMAIL="butler@local")


def write(root, rel, text):
    full = os.path.join(root, rel)
    os.makedirs(os.path.dirname(full) or root, exist_ok=True)
    with open(full, "w", encoding="utf-8") as fh:
        fh.write(text)


def read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8") as fh:
        return fh.read().strip()


def main():
    root = tempfile.mkdtemp(prefix="butler-vault-")
    vault = Repo.open_or_init(root)
    print("仓库：%s" % root)

    write(root, "memory/today.md", "今天：调了骑行模式\n")
    write(root, "conf/app.yaml", "ride:\n  auto_answer: false\n")
    first = vault.snapshot("初始化 vault")
    print("1) 初始快照 %s" % first[:7])

    # ---- agent 要改东西：改之前先记一笔（这一步等价于面板上的「备份一下」）
    write(root, "memory/today.md", "今天：骑行模式 + 播报改成联系人称呼\n")
    base = vault.snapshot("agent 改了播报逻辑")
    print("2) 改动已快照 %s" % base[:7])

    # ---- 第二次改动翻车了：checkpoint 在进块时就记录，块里炸了也不影响已记录的状态
    try:
        with vault.checkpoint("再改一版配置前") as guard:
            write(root, "conf/app.yaml", "ride:\n  auto_answer: oops-not-bool\n")
            write(root, "memory/today.md", "今天：把播报彻底改坏了\n")
            raise RuntimeError("agent 第三步失败")
    except RuntimeError as exc:
        print("3) 模拟失败：%s（快照仍在 %s）" % (exc, guard.sha[:7]))

    print("4) 现在的状态：")
    for e in vault.status():
        print("     %-22s %s" % (e.path, e.summary))

    print("5) 变更摘要（面板要显示的那一段）：")
    for line in vault.diff().splitlines():
        if line.startswith(("diff --git", "+", "-")) and not line.startswith(("+++", "---")):
            print("     " + line)

    # ---- 用户说「配置先退回去」，只撤一个文件，HEAD 不动
    vault.restore(vault.head(), ["conf/app.yaml"])
    print("6) 只撤 conf/app.yaml → %r" % read(root, "conf/app.yaml").replace("\n", " / "))
    print("   HEAD 还是 %s（没有新提交）" % vault.head()[:7])

    # ---- 用户决定保留播报改动，把翻车的那部分丢掉
    vault.snapshot("保留播报改动，丢弃翻车配置")
    print("7) 历史：")
    for c in vault.log(10):
        print("     %s %s" % (c.short, c.subject))

    # ---- 用户说「整体退回上一次」
    vault.rollback("HEAD~1", hard=True)
    print("8) 整库回滚到 HEAD~1 → today.md = %r" % read(root, "memory/today.md"))
    print("   干净：%s   HEAD：%s" % (not vault.is_dirty(), vault.head()[:7]))

    try:
        vault.snapshot("没有变化")
    except NothingToCommit:
        print("9) 幂等：没有变化就不产生空提交")

    loose, packed = vault.object_count()
    print("10) 仓库体量：松散 %d 个对象，打包 %d 个；分支 %s"
          % (loose, packed, vault.branches()))

    # ---- 真 git 验收
    print("\n真 git 读同一个仓库：")
    for args in (["fsck", "--strict"], ["status", "--porcelain"], ["log", "--oneline"]):
        p = subprocess.run(["git", "-C", root] + args, env=ENV,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        body = (p.stdout + p.stderr).decode("utf-8", "replace").strip()
        print("  git %-18s → exit=%d %s" % (" ".join(args), p.returncode,
                                            body if body else "(无输出)"))
    shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()
