"""butler_git.api —— 面向 Butler 的 Git 门面。

只暴露 Butler 真正需要的动作：看状态、打快照、查历史、看差异、回滚单个文件或整库。
底层复用 _core（minigit 的复刻实现），因此**不需要目标机器上有 git 可执行文件**。
"""

import contextlib
import io
import os
import threading
from collections.abc import Iterable

from . import _core

_LOCK = threading.RLock()  # chdir 是进程级的，所有命令串行化


class GitError(Exception):
    """内核返回非 0 时抛出；message 保留 git 的原话，便于直接展示给用户。"""

    def __init__(self, code, message, stdout="", stderr=""):
        super().__init__(message)
        self.code = code
        self.stdout = stdout
        self.stderr = stderr


class NothingToCommit(GitError):
    """工作区没有任何变化（快照是幂等的，这不算错误）。"""


class StatusEntry:
    __slots__ = ("index", "path", "unmerged", "work")

    def __init__(self, path, index, work, unmerged=False):
        self.path, self.index, self.work, self.unmerged = path, index, work, unmerged

    def __repr__(self):
        return f"StatusEntry({self.path!r}, {self.index!r}, {self.work!r})"

    @property
    def summary(self):
        if self.unmerged:
            return "冲突"
        if self.index in ("A", "M", "D") and self.work == " ":
            return {"A": "新增待提交", "M": "修改待提交", "D": "删除待提交"}[self.index]
        if self.work == "D":
            return "已删除"
        if self.work == "M":
            return "已修改"
        return "变化"


class Commit:
    __slots__ = ("author", "parents", "sha", "short", "subject", "when")

    def __init__(self, sha, subject, author="", when=0, parents=None, short=None):
        self.sha = sha
        self.short = short or sha[:7]
        self.subject = subject
        self.author = author
        self.when = when
        self.parents = parents or []

    def __repr__(self):
        return f"Commit({self.short} {self.subject})"

    def as_dict(self):
        return {
            "sha": self.sha,
            "short": self.short,
            "subject": self.subject,
            "author": self.author,
            "when": self.when,
            "parents": self.parents,
        }


def _run(args, cwd):
    """在 cwd 下跑一条内核命令，抓走 stdout/stderr，返回 (code, out, err)。"""
    with _LOCK:
        prev = os.getcwd()
        out, err = io.StringIO(), io.StringIO()
        try:
            os.chdir(cwd)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = _core.main(["minigit"] + [str(a) for a in args])
                except SystemExit as exc:
                    code = exc.code if isinstance(exc.code, int) else 128
        finally:
            os.chdir(prev)
    return code, out.getvalue(), err.getvalue()


class Repo:
    """一个仓库句柄。所有方法都不改变进程 cwd，也不打印到调用方的 stdout。"""

    def __init__(self, path, gitdir=None):
        self.path = os.path.abspath(path)
        self._gitdir = gitdir

    # ---------------------------------------------------------------- 打开
    @classmethod
    def open(cls, path="."):
        """向上找 .git；找不到抛 GitError。自己走目录，不调用内核的 die()，免得住调用方 stderr 里喷 fatal。"""
        start = os.path.abspath(path)
        cur = start
        while True:
            dotgit = os.path.join(cur, ".git")
            if os.path.isdir(dotgit):
                return cls(cur, dotgit)
            if os.path.isdir(os.path.join(cur, "objects")) and os.path.exists(
                os.path.join(cur, "HEAD")
            ):
                return cls(cur, cur)  # bare
            parent = os.path.dirname(cur)
            if parent == cur:
                raise GitError(128, f"not a git repository: {start}")
            cur = parent

    @classmethod
    def init(cls, path, branch="main", allow_nested=True):
        """在 path 建一个新仓库。

        allow_nested=True（默认）：允许嵌在别人的仓库里面（vault 就是 data/vault 这种位置），
        建出来的 .git 只属于 path 自己，外层仓库看不到里面的提交。
        allow_nested=False：path 落在已有仓库内就拒绝。
        """
        path = os.path.abspath(path)
        if not allow_nested:
            try:
                above = cls.open(path)
            except GitError:
                above = None
            if above is not None and above.path != path:
                raise GitError(
                    128,
                    f"refuse to init inside existing repository {above.path} "
                    "(pass allow_nested=True or use a directory outside it)",
                )
        os.makedirs(path, exist_ok=True)
        code, out, err = _run(["init", "-b", branch, "."], path)
        if code != 0:
            raise GitError(code, err.strip() or "init failed", out, err)
        return cls(path, os.path.join(path, ".git"))

    @classmethod
    def open_or_init(cls, path, branch="main", exact=True):
        """exact=True（默认）：绝不自上而下认外层仓库，path 自己就是库根。

        Butler 的坑：vault 放在 <项目>/data/vault，项目本身是 git 仓库。走 git 语义向上找
        会挂到外层，一次 snapshot 就把用户整个项目提交了。所以这里只看 path 自己的 .git：
        有就用，没有就在 path 原地建一个（合法的嵌套仓库），外层历史永远不受影响。
        exact=False 才回到 git 的"向上找"语义。
        """
        path = os.path.abspath(path)
        if os.path.isdir(os.path.join(path, ".git")):
            return cls(path, os.path.join(path, ".git"))
        if os.path.isdir(os.path.join(path, "objects")) and os.path.exists(
            os.path.join(path, "HEAD")
        ):
            return cls(path, path)
        if exact:
            return cls.init(path, branch=branch)
        try:
            return cls.open(path)
        except GitError:
            return cls.init(path, branch=branch)

    @property
    def gitdir(self):
        return self._gitdir or os.path.join(self.path, ".git")

    @property
    def core(self):
        with _LOCK:
            try:
                return _core.Repo(self.path)
            except SystemExit as exc:
                raise GitError(128, f"not a git repository: {self.path}") from exc

    # ---------------------------------------------------------------- 查询
    def head(self) -> str | None:
        return self.core.head_sha()

    @property
    def is_empty(self) -> bool:
        return not self.head()

    def rev_parse(self, rev="HEAD") -> str:
        code, out, err = _run(["rev-parse", rev], self.path)
        if code != 0:
            raise GitError(code, err.strip() or (f"unknown revision {rev}"), out, err)
        return out.strip()

    def branches(self) -> list[str]:
        refs = sorted(self.core.refs_list("refs/heads"))
        return [r.replace("refs/heads/", "", 1) for r in refs]

    def status(self) -> list[StatusEntry]:
        code, out, err = _run(["status", "--porcelain"], self.path)
        if code != 0:
            raise GitError(code, err.strip() or "status failed", out, err)
        entries = []
        for line in out.splitlines():
            if len(line) < 4:
                continue
            x, y, path = line[0], line[1], line[3:]
            unmerged = (x + y) in ("UU", "AA", "UD", "DU", "AU", "UA")
            entries.append(StatusEntry(path, x, y, unmerged))
        return entries

    def is_dirty(self) -> bool:
        return bool(self.status())

    def changed_files(self) -> list[str]:
        return [e.path for e in self.status()]

    # ---------------------------------------------------------------- 快照
    def snapshot(
        self,
        message,
        paths: Iterable[str] | None = None,
        allow_empty: bool = False,
        author: str | None = None,
    ) -> str | None:
        """加入（默认 -A 全量）并提交，返回新提交 sha；没有变化返回 None。"""
        add_args = ["add", "-A"] if not paths else ["add"] + list(paths)
        code, out, err = _run(add_args, self.path)
        if code != 0:
            raise GitError(code, err.strip() or "add failed", out, err)
        args = ["commit", "-m", message]
        if allow_empty:
            args.append("--allow-empty")
        code, out, err = _run(args, self.path)
        if code != 0:
            if "nothing to commit" in (out + err):
                raise NothingToCommit(code, "nothing to commit", out, err)
            raise GitError(code, err.strip() or "commit failed", out, err)
        return self.head()

    def checkpoint(self, message):
        """上下文管理器：进块前打一次快照，块里抛异常也照样留下快照。"""
        repo = self

        class _Guard:
            sha = None

            def __enter__(self):
                try:
                    self.sha = repo.snapshot(message)
                except NothingToCommit:
                    self.sha = repo.head()
                return self

            def __exit__(self, *exc):
                return False  # 不吞异常

        return _Guard()

    # ---------------------------------------------------------------- 历史
    def log(self, limit=20) -> list[Commit]:
        code, out, err = _run(["log", "--oneline", "-n", str(limit)], self.path)
        if code != 0:
            raise GitError(code, err.strip() or "log failed", out, err)
        commits = []
        for line in out.splitlines():
            line = line.rstrip()
            if not line:
                continue
            short, _, subject = line.partition(" ")
            full = self._full_sha(short)
            commits.append(Commit(full, subject, short=short))
        return commits

    def _full_sha(self, short):
        """把 log --oneline 的短 sha 换成完整 id（内核支持前缀解析）。"""
        code, out, _err = _run(["rev-parse", short], self.path)
        return out.strip() if code == 0 else short

    def commit_detail(self, rev="HEAD") -> dict:
        sha = self.rev_parse(rev)
        info = self.core.odb.read_commit(sha)
        author = info.get("author", "")
        when = 0
        parts = author.rsplit(" ", 2)
        if len(parts) == 3 and parts[1].isdigit():
            when = int(parts[1])
        return {
            "sha": sha,
            "tree": info.get("tree"),
            "parents": info.get("parents", []),
            "author": author,
            "committer": info.get("committer", ""),
            "message": info.get("message", "").rstrip("\n"),
            "when": when,
        }

    def show(self, rev="HEAD") -> str:
        code, out, err = _run(["show", rev], self.path)
        if code != 0:
            raise GitError(code, err.strip() or "show failed", out, err)
        return out

    def diff(self, cached=False, rev=None, paths=None) -> str:
        args = ["diff"]
        if cached:
            args.append("--cached")
        if rev:
            args.append(rev)
        if paths:
            args += list(paths)
        code, out, err = _run(args, self.path)
        if code != 0:
            raise GitError(code, err.strip() or "diff failed", out, err)
        return out

    def object_count(self) -> tuple[int, int]:
        """(松散对象数, 打包对象数)：给面板显示仓库体量用。"""
        loose = 0
        objdir = os.path.join(self.gitdir, "objects")
        for root, _dirs, files in os.walk(objdir):
            if os.path.basename(root) == "pack" or "info" in root:
                continue
            if len(os.path.basename(root)) == 2:
                loose += len(files)
        packed = 0
        packdir = os.path.join(objdir, "pack")
        if os.path.isdir(packdir):
            for root, _d, files in os.walk(packdir):
                for f in files:
                    if f.endswith(".pack"):
                        packed += _count_pack_objects(os.path.join(root, f))
        return loose, packed

    # ---------------------------------------------------------------- 回滚
    def restore(self, rev, paths: Iterable[str]):
        """把若干路径恢复成 rev 里的样子（写工作区 + 对齐索引，不动 HEAD）。"""
        sha = self.rev_parse(rev)
        info = self.core.odb.read_commit(sha)
        tree = self.core.odb.flatten_tree(info["tree"])
        for rel in paths:
            rel = rel.replace(os.sep, "/")
            full = os.path.join(self.path, rel)
            entry = tree.get(rel)
            if entry is None:
                if os.path.lexists(full):
                    os.remove(full)
                _run(["rm", "--cached", rel], self.path)
                continue
            mode, blob = entry
            _typ, data = self.core.odb.read(blob)
            os.makedirs(os.path.dirname(full) or self.path, exist_ok=True)
            if mode == "120000":
                if os.path.lexists(full):
                    os.remove(full)
                os.symlink(data.decode("utf-8", "surrogateescape"), full)
            else:
                with open(full, "wb") as fh:
                    fh.write(data)
                os.chmod(full, 0o755 if mode == "100755" else 0o644)
            code, out, err = _run(["add", rel], self.path)
            if code != 0:
                raise GitError(code, err.strip() or "add failed", out, err)

    def rollback(self, rev, paths: Iterable[str] | None = None, hard=False):
        """整库回滚：默认只把索引与工作区挪到 rev（等价 reset --mixed）。"""
        if paths:
            return self.restore(rev, paths)
        args = ["reset", "--hard" if hard else "--mixed", rev]
        code, out, err = _run(args, self.path)
        if code != 0:
            raise GitError(code, err.strip() or "reset failed", out, err)
        return out


def _count_pack_objects(pack_path):
    """从 .idx 读对象数（fanout 最后一项），不解析整个包。"""
    idx = pack_path[:-5] + ".idx"
    try:
        with open(idx, "rb") as fh:
            fh.seek(8 + 255 * 4)
            return int.from_bytes(fh.read(4), "big")
    except OSError:
        return 0
