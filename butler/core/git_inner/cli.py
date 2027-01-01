"""butler-git 命令行：给 Butler 的 shell 工具、cron 任务和 TUI 用。

python3 -m butler_git status
python3 -m butler_git snapshot -m "改播报前"
python3 -m butler_git log -n 5
python3 -m butler_git serve --socket /tmp/butler-git.sock
"""

import argparse
import sys

from .api import GitError, NothingToCommit, Repo


def _repo(args):
    return Repo.open(args.repo)


def main(argv=None):
    p = argparse.ArgumentParser(prog="butler-git", description="Butler 内嵌 Git（REA 复刻）")
    p.add_argument("--repo", default=".", help="仓库路径（默认当前目录，向上找 .git）")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("init", help="把某个目录纳管（不存在就创建）")
    sp.add_argument("--branch", default="main")
    sub.add_parser("status", help="工作区状态")
    sp = sub.add_parser("snapshot", help="打快照（add -A 后提交）")
    sp.add_argument("-m", "--message", required=True)
    sp.add_argument("paths", nargs="*", help="只快照这些路径")
    sp.add_argument("--allow-empty", action="store_true")
    sp = sub.add_parser("log", help="提交历史")
    sp.add_argument("-n", "--limit", type=int, default=10)
    sp = sub.add_parser("show", help="看某个提交")
    sp.add_argument("rev", nargs="?", default="HEAD")
    sp = sub.add_parser("diff", help="看差异")
    sp.add_argument("--cached", action="store_true")
    sp.add_argument("rev", nargs="?")
    sp = sub.add_parser("restore", help="把文件恢复成某个提交里的样子")
    sp.add_argument("rev")
    sp.add_argument("paths", nargs="+")
    sp = sub.add_parser("rollback", help="整库回滚到某个提交")
    sp.add_argument("rev")
    sp.add_argument("--hard", action="store_true")
    sp.add_argument("--yes", action="store_true", help="跳过确认（脚本里用）")
    sub.add_parser("branches", help="分支列表")
    sp = sub.add_parser("serve", help="起本地 IPC 服务")
    sp.add_argument("--socket", required=True)
    sp.add_argument("--init", action="store_true", help="仓库不存在时自动 init")

    args = p.parse_args(argv)
    try:
        if args.cmd == "serve":
            from .service import Service

            svc = Service(args.repo, args.socket, init=args.init).start()
            print(f"butler-git listening on {args.socket} (repo={svc.repo.path})")
            try:
                import time

                while True:
                    time.sleep(3600)
            except KeyboardInterrupt:
                svc.stop()
            return 0

        if args.cmd == "init":
            repo = Repo.init(args.repo, branch=args.branch)
            print(f"initialized {repo.path} (branch={args.branch})")
            return 0

        repo = _repo(args)
        if args.cmd == "status":
            entries = repo.status()
            if not entries:
                print("clean")
            for e in entries:
                print(f"{e.index}{e.work} {e.path}  ({e.summary})")
            return 0
        if args.cmd == "snapshot":
            try:
                sha = repo.snapshot(args.message, args.paths or None, args.allow_empty)
            except NothingToCommit:
                print("nothing to commit")
                return 1
            print("snapshot {}".format((sha or "")[:7]))
            return 0
        if args.cmd == "log":
            for c in repo.log(args.limit):
                print(f"{c.short} {c.subject}")
            return 0
        if args.cmd == "show":
            sys.stdout.write(repo.show(args.rev))
            return 0
        if args.cmd == "diff":
            sys.stdout.write(repo.diff(args.cached, args.rev))
            return 0
        if args.cmd == "restore":
            repo.restore(args.rev, args.paths)
            print("restored {} from {}".format(", ".join(args.paths), args.rev))
            return 0
        if args.cmd == "rollback":
            if not args.yes:
                head = (repo.head() or "")[:7]
                print(f"这将把 {repo.path} 的索引与工作区移到 {args.rev}（HEAD 之前是 {head}）。")
                print("确认请加 --yes 重跑。")
                return 2
            repo.rollback(args.rev, hard=args.hard)
            print("now at {}".format((repo.head() or "")[:7]))
            return 0
        if args.cmd == "branches":
            current = repo.core.head_branch()
            for name in repo.branches():
                print(f"* {name}" if current == "refs/heads/" + name else f"  {name}")
            return 0
    except GitError as exc:
        sys.stderr.write(f"butler-git: {exc}\n")
        return exc.code or 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
