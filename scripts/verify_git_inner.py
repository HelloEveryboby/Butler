#!/usr/bin/env python3
# ruff: noqa: E741, UP031  # 从内核自己的验证套件移植过来，保持与源文件逐行对应
"""
verify_git_inner.py —— 主内内核（butler/core/git_inner）的 REA 验证套件
=====================================================================

核心思路：**同一份磁盘格式，两边都要认**。
  · 内核算出来的仓库 → 真 git 能 fsck / status / log / diff / merge 正常读
  · git 写出来的仓库（含 gc 打包）→ 内核能读、能算差异、能继续提交
  · 同一操作下，两边输出逐字节对齐（status --porcelain / diff / show / log）

运行（需要本机有 git；属于本地/发布前验收，不在 CI 的单元测试里跑）：
    python3 scripts/verify_git_inner.py            # 全量 58 项
    python3 scripts/verify_git_inner.py --keep     # 保留临时仓库用于手工检查
"""

import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
PY = sys.executable or "python3"

ENV = dict(os.environ)
ENV.update(
    {
        "GIT_AUTHOR_NAME": "Rea Bot",
        "GIT_AUTHOR_EMAIL": "rea@example.com",
        "GIT_COMMITTER_NAME": "Rea Bot",
        "GIT_COMMITTER_EMAIL": "rea@example.com",
        "GIT_AUTHOR_DATE": "1700000000 +0800",
        "GIT_COMMITTER_DATE": "1700000000 +0800",
        "GIT_CONFIG_NOSYSTEM": "1",
        "HOME": tempfile.mkdtemp(prefix="mg-home-"),
    }
)

PASS = 0
FAIL = 0
FAILED = []


def run(cmd, cwd, expect=0, stdin=None, env=None):
    p = subprocess.run(cmd, cwd=cwd, env=env or ENV, input=stdin, capture_output=True)
    if expect is not None and p.returncode != expect:
        raise RuntimeError(
            "命令失败(%d): %s\n%s\n%s"
            % (
                p.returncode,
                " ".join(cmd),
                p.stdout.decode("utf-8", "replace"),
                p.stderr.decode("utf-8", "replace"),
            )
        )
    return p


def git(cwd, *args, **kw):
    return run(["git"] + list(args), cwd, **kw)


PKG_ENV = dict(ENV, PYTHONPATH=REPO_ROOT + os.pathsep + ENV.get("PYTHONPATH", ""))

# 内嵌内核自带与 git 对齐的命令行（init/status/diff/log/show/merge/branch/...），
# 直接调它的 main()，这样输出格式和真 git 逐字节可比。
KERNEL_CLI = (
    "import sys;"
    "from butler.core.git_inner._core import main;"
    "sys.exit(main(['minigit'] + sys.argv[1:]))"
)


def mg(cwd, *args, **kw):
    """把内嵌内核当成 git 的替身来跑。"""
    return run([PY, "-c", KERNEL_CLI] + list(args), cwd, env=PKG_ENV, **kw)


def out(p):
    return p.stdout.decode("utf-8", "replace")


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        FAILED.append(name)
        print(
            "  ✗ {}{}".format(
                name, ("\n      " + detail.replace("\n", "\n      ")) if detail else ""
            )
        )


def same(name, a, b):
    ok = a == b
    check(name, ok, "" if ok else f"--- 期望 ---\n{a}\n--- 实际 ---\n{b}")


def write(repo, rel, content):
    full = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(full) or repo, exist_ok=True)
    mode = "wb" if isinstance(content, bytes) else "w"
    with open(full, mode) as fh:
        fh.write(content)


def read(repo, rel):
    with open(os.path.join(repo, rel), encoding="utf-8") as fh:
        return fh.read()


def init_pair(root, name):
    """同时建两个仓库：一个给 minigit 写，一个给 git 写，用来做镜像对照。"""
    mgdir = os.path.join(root, name + "-mg")
    gtdir = os.path.join(root, name + "-git")
    os.makedirs(mgdir)
    os.makedirs(gtdir)
    mg(mgdir, "init", "-b", "main", ".")
    git(gtdir, "init", "-q", "-b", "main", ".")
    git(gtdir, "config", "user.name", "Rea Bot")
    git(gtdir, "config", "user.email", "rea@example.com")
    return mgdir, gtdir


# ---------------------------------------------------------------- 1. 对象层
def case_objects(root):
    print("\n[1] 对象层：hash-object / write-tree / cat-file 与 git 同值")
    d = os.path.join(root, "obj")
    os.makedirs(d)
    mg(d, "init", "-b", "main", ".")
    write(d, "a.txt", "hello\n")
    write(d, "dir/b.txt", "world\n")

    mg_hash = out(mg(d, "hash-object", "a.txt")).strip()
    git_hash = out(git(d, "hash-object", "a.txt")).strip()
    same("blob sha1 与 git hash-object 一致", mg_hash, git_hash)

    mg(d, "hash-object", "-w", "a.txt")
    check("对象写入后 git 能 cat-file", out(git(d, "cat-file", "-p", mg_hash)) == "hello\n")

    mg(d, "add", "-A")
    mg_tree = out(mg(d, "write-tree")).strip()
    git_tree = out(git(d, "write-tree")).strip()
    same("write-tree 与 git write-tree 同值", mg_tree, git_tree)

    same(
        "ls-tree -r 与 git 一致",
        out(mg(d, "ls-tree", "-r", "HEAD")).strip()
        if False
        else out(mg(d, "ls-tree", "-r", mg_tree)).strip(),
        out(git(d, "ls-tree", "-r", git_tree)).strip(),
    )

    mg_commit = out(mg(d, "commit-tree", mg_tree, "-m", "tree only")).strip()
    same("commit-tree 产物 git 可读", out(git(d, "cat-file", "-t", mg_commit)).strip(), "commit")
    check("git fsck 认可 minigit 的原始对象", git(d, "fsck", "--strict", expect=0) is not None)


# ------------------------------------------------- 2. porcelain 与真实 git 对齐
def case_porcelain(root):
    print("\n[2] 工作区状态 / 差异：与 git 逐字节对齐")
    r = os.path.join(root, "flow")
    os.makedirs(r)
    mg(r, "init", "-b", "main", ".")
    git(r, "config", "user.name", "Rea Bot")
    git(r, "config", "user.email", "rea@example.com")

    write(r, "a.txt", "one\n")
    write(r, "b.txt", "two\n")
    mg(r, "add", "-A")
    same(
        "add 之后 status --porcelain 一致",
        out(mg(r, "status", "--porcelain")),
        out(git(r, "status", "--porcelain")),
    )
    mg(r, "commit", "-m", "initial")
    same("提交后 git 认为工作区干净", out(git(r, "status", "--porcelain")), "")
    same("提交后 fsck 通过", out(git(r, "fsck", "--strict", "--no-progress")).strip(), "")

    # 改动、删除、未跟踪、模式变化
    write(r, "a.txt", "one\ntwo\n")
    write(r, "c.txt", "new file\n")
    os.remove(os.path.join(r, "b.txt"))
    mg(r, "add", "a.txt")
    same(
        "混合状态下的 status --porcelain 一致",
        out(mg(r, "status", "--porcelain")),
        out(git(r, "status", "--porcelain")),
    )
    same(
        "暂存区差异 diff --cached 一致",
        out(mg(r, "diff", "--cached")),
        out(git(r, "diff", "--cached")),
    )
    same("工作区差异 diff 一致", out(mg(r, "diff")), out(git(r, "diff")))

    write(r, "b.txt", "two\n")
    mg(r, "add", "-A")
    write(r, "b.txt", "two\nthree\n")
    same("未暂存改动 diff 一致", out(mg(r, "diff")), out(git(r, "diff")))

    mg(r, "commit", "-m", "second")
    same("第二次提交后 show 一致", out(mg(r, "show", "HEAD")), out(git(r, "show", "HEAD")))
    same("log --oneline 一致", out(mg(r, "log", "--oneline")), out(git(r, "log", "--oneline")))
    same(
        "diff <commit> 一致（提交对工作区）",
        out(mg(r, "diff", "HEAD~1")),
        out(git(r, "diff", "HEAD~1")),
    )
    same(
        "diff <commit1> <commit2> 一致（提交对提交）",
        out(mg(r, "diff", "HEAD~1", "HEAD")),
        out(git(r, "diff", "HEAD~1", "HEAD")),
    )

    # 模式变化
    os.chmod(os.path.join(r, "a.txt"), 0o755)
    same(
        "chmod 之后的 status --porcelain 一致",
        out(mg(r, "status", "--porcelain")),
        out(git(r, "status", "--porcelain")),
    )
    mg(r, "add", "-A")
    same(
        "chmod 暂存后 git 看到 mode 变化",
        [l for l in out(git(r, "ls-files", "-s")).splitlines() if "a.txt" in l][0][:6],
        "100755",
    )


# ------------------------------------------------------------ 3. 分支与合并
def case_branches(root):
    print("\n[3] 分支 / 检出 / 合并：把 git 当裁判")
    r = os.path.join(root, "merge")
    os.makedirs(r)
    mg(r, "init", "-b", "main", ".")
    git(r, "config", "user.name", "Rea Bot")
    git(r, "config", "user.email", "rea@example.com")
    write(r, "base.txt", "base\n")
    mg(r, "add", "-A")
    mg(r, "commit", "-m", "base")

    # 快进合并
    mg(r, "checkout", "-b", "ff")
    write(r, "ff.txt", "ff\n")
    mg(r, "add", "-A")
    mg(r, "commit", "-m", "ff work")
    mg(r, "checkout", "main")
    mg(r, "merge", "ff")
    same(
        "快进合并后 HEAD 等于分支头", out(mg(r, "rev-parse", "HEAD")), out(mg(r, "rev-parse", "ff"))
    )

    # 三方合并（不同文件）
    mg(r, "checkout", "-b", "topic")
    write(r, "topic.txt", "topic\n")
    mg(r, "add", "-A")
    mg(r, "commit", "-m", "topic work")
    mg(r, "checkout", "main")
    write(r, "main.txt", "main\n")
    mg(r, "add", "-A")
    mg(r, "commit", "-m", "main work")
    mg(r, "merge", "topic")
    parents = out(git(r, "cat-file", "-p", "HEAD")).split("parent ")[1:]
    check("自动合并产生双亲提交", len(parents) == 2)
    check(
        "合并后两个文件都在",
        os.path.exists(os.path.join(r, "topic.txt"))
        and os.path.exists(os.path.join(r, "main.txt")),
    )
    same("合并后 git 认为工作区干净", out(git(r, "status", "--porcelain")), "")
    check("合并后 fsck 通过", out(git(r, "fsck", "--strict")).strip() == "")

    # 冲突合并：先在主干放一个基线版本，让两边「都改同一文件」→ 经典 modify/modify（UU）
    write(r, "shared.txt", "line\nbase\n")
    mg(r, "add", "-A")
    mg(r, "commit", "-m", "shared base")
    mg(r, "checkout", "-b", "conflict")
    write(r, "shared.txt", "line\nconflict-b\n")
    mg(r, "add", "-A")
    mg(r, "commit", "-m", "conflict side")
    mg(r, "checkout", "main")
    write(r, "shared.txt", "line\nconflict-a\n")
    mg(r, "add", "-A")
    mg(r, "commit", "-m", "conflict main")
    p = mg(r, "merge", "conflict", expect=1)
    content = read(r, "shared.txt")
    check(
        "冲突时写入冲突标记",
        "<<<<<<< HEAD" in content and "=======" in content and ">>>>>>>" in content,
    )
    check(
        "冲突时退出码为 1 且提示 MERGE",
        "Automatic merge failed" in p.stderr.decode("utf-8", "replace"),
    )

    same("冲突期间 diff --cc 与 git 逐字节一致", out(mg(r, "diff")), out(git(r, "diff")))

    # git 在冲突期间应该看到 UU（说明索引里 1/2/3 三个阶段被正确写出）
    same(
        "冲突期间 git status 报 UU",
        [l for l in out(git(r, "status", "--porcelain")).splitlines() if "shared.txt" in l],
        ["UU shared.txt"],
    )
    same(
        "冲突期间 minigit status 也报 UU",
        [l for l in out(mg(r, "status", "--porcelain")).splitlines() if "shared.txt" in l],
        ["UU shared.txt"],
    )
    stages = [l.split()[2] for l in out(git(r, "ls-files", "-s", "shared.txt")).splitlines()]
    check("冲突期间 git 看到 1/2/3 三个阶段", stages == ["1", "2", "3"], str(stages))
    check(
        "未解决冲突时 commit 被拒绝",
        mg(r, "commit", "-m", "should fail", expect=1) is not None
        and "unmerged"
        in mg(r, "commit", "-m", "should fail", expect=1).stderr.decode("utf-8", "replace"),
    )

    # 人工解决后提交，父提交应有两个
    write(r, "shared.txt", "line\nresolved\n")
    mg(r, "add", "-A")
    mg(r, "commit", "-m", "resolve conflict")
    parents = out(git(r, "cat-file", "-p", "HEAD")).split("parent ")[1:]
    check("解决冲突后提交仍是双亲", len(parents) == 2)
    check("解决冲突后 fsck 通过", out(git(r, "fsck", "--strict")).strip() == "")

    # 检出历史提交（分离 HEAD）+ reset --hard
    old = out(mg(r, "rev-parse", "main~2")).strip()
    mg(r, "checkout", old)
    same("分离检出后 git 的 HEAD 指向同一提交", out(git(r, "rev-parse", "HEAD")).strip(), old)
    same("分离检出后工作区干净", out(git(r, "status", "--porcelain")), "")
    mg(r, "checkout", "main")
    mg(r, "reset", "--hard", "main")
    same("reset --hard 后工作区干净", out(git(r, "status", "--porcelain")), "")


# ------------------------------------------------------ 4. 读 git 的打包对象
def case_packed(root):
    print("\n[4] 打包对象：git gc 之后 minigit 仍能读（含增量链）")
    r = os.path.join(root, "packed")
    os.makedirs(r)
    git(r, "init", "-q", "-b", "main", ".")
    git(r, "config", "user.name", "Rea Bot")
    git(r, "config", "user.email", "rea@example.com")
    body = ""
    for i in range(30):
        body += "line %d: the quick brown fox jumps over the lazy dog\n" % i
        write(r, "big.txt", body)
        git(r, "add", "-A")
        git(r, "commit", "-qm", "commit %d" % i)
    git(r, "gc", "-q", "--aggressive", "--prune=now")
    packs = os.listdir(os.path.join(r, ".git", "objects", "pack"))
    check("仓库已被 git 完全打包（.pack 存在）", any(p.endswith(".pack") for p in packs))

    head = out(git(r, "rev-parse", "HEAD")).strip()
    same("minigit 能解析打包后的 HEAD", out(mg(r, "rev-parse", "HEAD")).strip(), head)
    same("minigit 能类型化打包对象", out(mg(r, "cat-file", "-t", "HEAD")).strip(), "commit")
    same(
        "minigit 读到的大小与 git 一致",
        out(mg(r, "cat-file", "-s", "HEAD")).strip(),
        out(git(r, "cat-file", "-s", "HEAD")).strip(),
    )
    same(
        "minigit ls-tree -r 与 git 一致",
        out(mg(r, "ls-tree", "-r", "HEAD")).strip(),
        out(git(r, "ls-tree", "-r", "HEAD")).strip(),
    )
    same("minigit log 与 git 一致", out(mg(r, "log", "--oneline")), out(git(r, "log", "--oneline")))
    check("打包仓库里 minigit 可继续提交", mg(r, "add", "-A", expect=0) is not None)
    write(r, "after-gc.txt", "after gc\n")
    mg(r, "add", "-A")
    mg(r, "commit", "-m", "commit after gc")
    check("继续提交后 git fsck 通过", out(git(r, "fsck", "--strict")).strip() == "")


# ------------------------------------------------------------ 5. 本地克隆
def case_clone(root):
    print("\n[5] clone：把打包仓库克隆出来再交给 git 验收")
    src = os.path.join(root, "packed")
    dst = os.path.join(root, "cloned")
    mg(root, "clone", src, dst)
    same(
        "克隆后 HEAD 一致",
        out(mg(dst, "rev-parse", "HEAD")).strip(),
        out(git(src, "rev-parse", "HEAD")).strip(),
    )
    same("克隆后 git 认为工作区干净", out(git(dst, "status", "--porcelain")), "")
    check("克隆后 git fsck 通过", out(git(dst, "fsck", "--strict")).strip() == "")
    same("克隆后文件内容一致", read(dst, "big.txt"), read(src, "big.txt"))
    same("克隆后 log 一致", out(mg(dst, "log", "--oneline")), out(git(dst, "log", "--oneline")))


# ------------------------------------------------------ 6. 引用/标签/配置
def case_refs(root):
    print("\n[6] 引用、标签、配置")
    r = os.path.join(root, "flow")
    mg(r, "tag", "v1", "HEAD~1")
    same(
        "轻量标签与 git 读到的一致",
        out(git(r, "rev-parse", "v1")).strip(),
        out(mg(r, "rev-parse", "v1")).strip(),
    )
    mg(r, "branch", "check", "HEAD~1")
    same(
        "新建分支与 git 读到的一致",
        out(git(r, "rev-parse", "check")).strip(),
        out(mg(r, "rev-parse", "check")).strip(),
    )
    same(
        "rev-parse HEAD~1 与 git 一致",
        out(mg(r, "rev-parse", "HEAD~1")).strip(),
        out(git(r, "rev-parse", "HEAD~1")).strip(),
    )
    mg(r, "config", "user.name", "Config Test")
    same(
        "config 写入后 git config 读得到", out(git(r, "config", "user.name")).strip(), "Config Test"
    )
    mg(r, "update-ref", "refs/heads/manual", "HEAD")
    same(
        "update-ref 与 git 一致",
        out(git(r, "rev-parse", "manual")).strip(),
        out(mg(r, "rev-parse", "HEAD")).strip(),
    )


# ------------------------------------------------------------ 7. .gitignore
def case_ignore(root):
    print("\n[7] .gitignore 与未跟踪文件")
    r = os.path.join(root, "flow")
    write(r, ".gitignore", "*.log\nbuild/\n")
    write(r, "debug.log", "noise\n")
    write(r, "build/out.bin", "noise\n")
    write(r, "keep.txt", "keep\n")
    same(
        "忽略规则下 status --porcelain 一致",
        out(mg(r, "status", "--porcelain")),
        out(git(r, "status", "--porcelain")),
    )
    mg(r, "add", "-A")
    same(
        "add -A 不会加入被忽略的文件",
        [l for l in out(git(r, "ls-files")).splitlines() if l.endswith(".log")],
        [],
    )


# --------------------------------------------------- 8. 冲突期的组合差异（--cc）
def case_conflict_diff(root):
    print("\n[8] 冲突期 diff：diff --cc 的稠密组合格式")
    r = os.path.join(root, "cc")
    os.makedirs(r)
    mg(r, "init", "-b", "main", ".")
    git(r, "config", "user.name", "Rea Bot")
    git(r, "config", "user.email", "rea@example.com")
    lines = "".join("%d base\n" % i for i in range(1, 13))
    write(r, "s.txt", lines)
    mg(r, "add", "-A")
    mg(r, "commit", "-m", "base")
    mg(r, "checkout", "-b", "side")
    write(
        r,
        "s.txt",
        lines.replace("5 base", "5 theirs").replace("9 base", "9 theirs") + "tail theirs\n",
    )
    mg(r, "add", "-A")
    mg(r, "commit", "-m", "side work")
    mg(r, "checkout", "main")
    write(r, "s.txt", lines.replace("5 base", "5 ours").replace("3 base", "3 ours"))
    mg(r, "add", "-A")
    mg(r, "commit", "-m", "main work")
    mg(r, "merge", "side", expect=1)
    same("多段冲突时 diff --cc 与 git 一致", out(mg(r, "diff")), out(git(r, "diff")))

    # 单段冲突（改动只在一处）
    r2 = os.path.join(root, "cc-single")
    os.makedirs(r2)
    mg(r2, "init", "-b", "main", ".")
    git(r2, "config", "user.name", "Rea Bot")
    git(r2, "config", "user.email", "rea@example.com")
    write(r2, "s.txt", "line\nbase\n")
    mg(r2, "add", "-A")
    mg(r2, "commit", "-m", "base")
    mg(r2, "checkout", "-b", "side")
    write(r2, "s.txt", "line\ntheirs\n")
    mg(r2, "add", "-A")
    mg(r2, "commit", "-m", "side")
    mg(r2, "checkout", "main")
    write(r2, "s.txt", "line\nours\n")
    mg(r2, "add", "-A")
    mg(r2, "commit", "-m", "main")
    mg(r2, "merge", "side", expect=1)
    same("单段冲突时 diff --cc 与 git 一致", out(mg(r2, "diff")), out(git(r2, "diff")))


def main():
    keep = "--keep" in sys.argv
    root = tempfile.mkdtemp(prefix="mg-verify-")
    print(f"minigit REA 验证 —— 临时目录：{root}")
    try:
        case_objects(root)
        case_porcelain(root)
        case_branches(root)
        case_packed(root)
        case_clone(root)
        case_refs(root)
        case_ignore(root)
        case_conflict_diff(root)
    finally:
        if keep:
            print(f"\n仓库保留在：{root}")
        else:
            shutil.rmtree(root, ignore_errors=True)

    print("\n结果：%d 通过 / %d 失败" % (PASS, FAIL))
    if FAIL:
        print("失败项：")
        for name in FAILED:
            print(f"  - {name}")
        return 1
    print("全部通过：磁盘格式与命令行为均与真实 git 对齐。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
