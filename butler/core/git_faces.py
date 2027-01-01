"""Butler 的两个 git 面：主内 / 主外。

    主内 Inner —— REA 逆向出来的内核（butler_git）
        管 Butler 自己日常"改文件"留下的痕迹：vault、记忆、配置、会话产物。
        这些不对外发布，要的是"改坏了能退回去"，所以需要的是本地库级历史：
        快照、看变更、单独撤一个文件、整体回滚。
        不依赖系统 git，磁盘格式与 git 完全兼容（真 git 能读、能 fsck）。

    主外 Outer —— 第一版 git_tools（原有能力，保持不动）
        管用户的项目仓库与远程：push、PR、worktree、切分支、逐文件暂存。
        必须有系统 git（PR 还要 gh），面向 GitHub / GitLab 这种"向外输出"的场景。

硬规则：一个仓库只属于一个面。
    · 库根落在 inner_root()（默认 <DATA_DIR>/vault）之下的仓库 → 主内
    · 其余所有仓库 → 主外
    · 跨面调用一律返回结构化拒绝，不猜、不降级成功。

为什么必须分开：
    · 主内往 vault 里写历史，如果它向上认了外层用户仓库，一次 snapshot 就把用户
      整个项目提交了（内核已用 exact=True 拦住）；
    · 主外要跑 `git push`，在没装 git 的机器上原来会静默返回"干净"，这里改成明确报错，
      只读动作（status/diff/log/show）才允许降级到主内内核去读。

对外只暴露两个东西：face_of(path) 判断归属，route(action, payload) 统一分发。
"""

from __future__ import annotations

import os
import shutil

try:  # 装进 Butler 之后包名是 butler.core.git_inner
    from butler.core.git_inner import GitError, NothingToCommit, Repo
    from butler.core.git_inner.api import StatusEntry
except Exception:  # 独立运行 / 测试
    from butler_git import GitError, NothingToCommit, Repo
    from butler_git.api import StatusEntry  # noqa: F401


# ---------------------------------------------------------------- 动作归属表
# 只有主内能做：本地库级历史
INNER_ONLY = frozenset({"snapshot", "rollback", "restore", "show", "object_count"})
# 只有主外能做：对外输出 / 逐文件操作
OUTER_ONLY = frozenset({"push", "pr", "stage", "unstage", "discard", "checkout"})
# 两边都有，按仓库归属决定
SHARED = frozenset({"status", "diff", "log", "commit", "branches"})
# 主外缺 git 时允许降级到主内内核只读执行的
READ_ONLY = frozenset({"status", "diff", "log", "show"})

INNER = "inner"
OUTER = "outer"


# ---------------------------------------------------------------- 归属判定
def inner_root() -> str:
    """主内库根。优先级：显式环境变量 > Butler DATA_DIR/vault > ~/.butler/vault。"""
    explicit = os.environ.get("BUTLER_INNER_VAULT")
    if explicit:
        return os.path.realpath(os.path.abspath(explicit))
    try:
        from butler.core.constants import DATA_DIR

        return os.path.realpath(os.path.join(str(DATA_DIR), "vault"))
    except Exception:
        return os.path.realpath(os.path.join(os.path.expanduser("~"), ".butler", "vault"))


def face_of(path=None) -> str:
    """这个路径归哪个面。只看位置，不看内容 —— 规则必须能被一句话说清。"""
    target = os.path.realpath(os.path.abspath(path or os.getcwd()))
    root = inner_root()
    if target == root or target.startswith(root + os.sep):
        return INNER
    return OUTER


# ---------------------------------------------------------------- 主内实现
def _inner_open(path) -> Repo:
    """只在主内库根上开仓，且必须自己是根（不向上认外层仓库）。"""
    return Repo.open_or_init(path)


def _inner_branch(repo: Repo) -> str:
    head = os.path.join(repo.gitdir, "HEAD")
    try:
        with open(head, encoding="utf-8") as fh:
            text = fh.read().strip()
        if text.startswith("ref: refs/heads/"):
            return text[len("ref: refs/heads/") :]
    except OSError:
        pass
    names = repo.branches()
    return names[0] if names else "main"


def _inner_status_compat(repo: Repo) -> dict:
    """输出结构与 GitStatus.to_dict() 一致，面板代码不用改。"""
    entries = repo.status()
    out = {
        "success": True,
        "face": INNER,
        "branch": _inner_branch(repo),
        "is_clean": not entries,
        "modified": [],
        "added": [],
        "deleted": [],
        "untracked": [],
        "conflicts": [],
        "ahead": 0,
        "behind": 0,
        "entries": [{"path": e.path, "summary": e.summary} for e in entries],
    }
    for e in entries:
        if e.index == "?":
            out["untracked"].append(e.path)
        elif e.unmerged:
            out["conflicts"].append(e.path)
        elif e.index == "A":
            out["added"].append(e.path)
        elif e.index == "D" or e.work == "D":
            out["deleted"].append(e.path)
        else:
            out["modified"].append(e.path)
    out["is_clean"] = not entries
    return out


def _parse_unified(text: str) -> dict:
    files, cur = [], None
    adds = dels = 0
    for line in text.splitlines():
        if line.startswith("diff --git "):
            path = line.split(" b/", 1)[-1]
            cur = {"file_path": path, "status": "M", "hunks": [], "lines": []}
            files.append(cur)
            continue
        if cur is None:
            continue
        if line.startswith("new file mode"):
            cur["status"] = "A"
        elif line.startswith("deleted file mode"):
            cur["status"] = "D"
        elif line.startswith("@@") and cur["status"] == "M":
            pass
        if line.startswith("+") and not line.startswith("+++"):
            adds += 1
        elif line.startswith("-") and not line.startswith("---"):
            dels += 1
        cur["lines"].append(line)
    return {"files": files, "total_additions": adds, "total_deletions": dels}


def _inner_diff_compat(repo: Repo, payload: dict) -> dict:
    text = repo.diff(
        cached=bool(payload.get("staged")),
        rev=payload.get("rev"),
        paths=payload.get("paths"),
    )
    parsed = _parse_unified(text)
    return {
        "success": True,
        "face": INNER,
        "unified": text,
        "files": parsed["files"],
        "total_additions": parsed["total_additions"],
        "total_deletions": parsed["total_deletions"],
    }


def _inner_log_compat(repo: Repo, limit: int) -> dict:
    commits = []
    for c in repo.log(limit):
        commits.append(
            {
                "hash": c.sha,
                "short_hash": c.short,
                "author": c.author,
                "message": c.subject,
                "when": c.when,
                "face": INNER,
            }
        )
    return {"success": True, "face": INNER, "commits": commits}


def _run_inner(action: str, payload: dict) -> dict:
    path = payload.get("path") or inner_root()
    if face_of(path) != INNER:
        return {
            "success": False,
            "face": INNER,
            "error": f"{path} 不在主内库根 {inner_root()} 之下；主内只服务 Butler 自己的目录",
        }
    repo = _inner_open(path)

    if action == "status":
        return _inner_status_compat(repo)
    if action == "diff":
        return _inner_diff_compat(repo, payload)
    if action == "log":
        return _inner_log_compat(repo, int(payload.get("limit", 20)))
    if action == "branches":
        return {"success": True, "face": INNER, "branches": repo.branches()}
    if action == "snapshot" or action == "commit":
        message = payload.get("message") or payload.get("title") or "快照"
        paths = payload.get("files") or payload.get("paths")
        try:
            sha = repo.snapshot(message, paths=paths)
        except NothingToCommit:
            return {
                "success": True,
                "face": INNER,
                "commit_hash": None,
                "unchanged": True,
                "message": message,
            }
        return {
            "success": True,
            "face": INNER,
            "commit_hash": sha,
            "unchanged": sha is None,
            "message": message,
        }
    if action == "show":
        return {
            "success": True,
            "face": INNER,
            "text": repo.show(payload.get("rev", "HEAD")),
        }
    if action == "restore":
        repo.restore(
            payload.get("rev", "HEAD"),
            payload.get("paths") or payload.get("files") or [],
        )
        return {"success": True, "face": INNER, "rev": payload.get("rev", "HEAD")}
    if action == "rollback":
        rev = payload.get("rev") or "HEAD~1"
        repo.rollback(rev, paths=payload.get("paths"), hard=bool(payload.get("hard", True)))
        return {"success": True, "face": INNER, "rev": rev, "head": repo.head()}
    if action == "object_count":
        loose, packed = repo.object_count()
        return {"success": True, "face": INNER, "loose": loose, "packed": packed}
    if action in OUTER_ONLY:
        return {
            "success": False,
            "face": INNER,
            "error": f"主内不做 {action}：vault 没有远程，这类操作归主外（用户在项目仓库里做）",
        }
    return {"success": False, "face": INNER, "error": f"主内不支持的动作: {action}"}


# ---------------------------------------------------------------- 主外实现
def _load_outer():
    """惰性导入第一版 git_tools，把它当成主外的实现。"""
    from butler.core.git_tools import git_tools

    return git_tools


def git_available() -> bool:
    return shutil.which("git") is not None


def _outer_unavailable(action: str, path: str, why: str) -> dict:
    if action in READ_ONLY:
        try:  # 只读动作允许用主内内核去读（不改任何东西）
            repo = Repo.open(path)
            if action == "status":
                got = _inner_status_compat(repo)
                got.update({"face": OUTER, "degraded": "inner-readonly", "reason": why})
                return got
            if action == "diff":
                got = _inner_diff_compat(repo, {})
                got.update({"face": OUTER, "degraded": "inner-readonly"})
                return got
            if action == "log":
                got = _inner_log_compat(repo, 20)
                got.update({"face": OUTER, "degraded": "inner-readonly"})
                return got
            if action == "show":
                return {
                    "success": True,
                    "face": OUTER,
                    "degraded": "inner-readonly",
                    "text": repo.show("HEAD"),
                }
        except GitError:
            pass
    return {
        "success": False,
        "face": OUTER,
        "error": why,
        "hint": "主外需要系统 git；装好 git 再试，或对 Butler 自己的目录用主内动作（snapshot/rollback）",
    }


def _run_outer(action: str, payload: dict) -> dict:
    path = payload.get("path") or os.getcwd()
    if face_of(path) == INNER:
        return {
            "success": False,
            "face": OUTER,
            "error": f"主内不做 {action}：{path} 属于主内库（vault 没有远程），这类操作应在项目仓库里由主外完成",
        }
    if not git_available():
        return _outer_unavailable(action, path, "系统未安装 git（或不在 PATH 中），主外不可用")
    outer = _load_outer()
    if not outer.is_git_repo(path):
        return {"success": False, "face": OUTER, "error": f"{path} 不是 git 仓库"}

    if action == "status":
        got = outer.get_status(path).to_dict()
        got.update({"success": True, "face": OUTER})
        return got
    if action == "diff":
        got = outer.get_diff(path, staged=bool(payload.get("staged"))).to_dict()
        got.update({"success": True, "face": OUTER})
        return got
    if action == "log":
        got = outer.get_log(path, max_count=int(payload.get("limit", 20)))
        for c in got:
            c["face"] = OUTER
        return {"success": True, "face": OUTER, "commits": got}
    if action == "branches":
        return {"success": True, "face": OUTER, "branches": outer.list_branches(path)}
    if action == "commit":
        got = outer.commit(
            payload.get("message", "更新"),
            path,
            files=payload.get("files"),
            amend=bool(payload.get("amend")),
        )
        got["face"] = OUTER
        return got
    if action == "stage":
        return {
            "success": outer.stage_file(payload.get("file", "."), path),
            "face": OUTER,
        }
    if action == "unstage":
        return {
            "success": outer.unstage_file(payload.get("file", "."), path),
            "face": OUTER,
        }
    if action == "discard":
        return {
            "success": outer.discard_changes(payload.get("file", "."), path),
            "face": OUTER,
        }
    if action == "checkout":
        return {
            "success": outer.checkout_branch(
                payload.get("branch", ""), path, create=bool(payload.get("create"))
            ),
            "face": OUTER,
        }
    if action == "push":
        got = outer.push(
            remote=payload.get("remote", "origin"),
            branch=payload.get("branch", ""),
            path=path,
            force=bool(payload.get("force")),
            upstream=bool(payload.get("upstream")),
        )
        got["face"] = OUTER
        return got
    if action == "pr":
        got = outer.create_pr(
            payload.get("title", "Butler PR"),
            payload.get("body", ""),
            base_branch=payload.get("base", "main"),
            head_branch=payload.get("head", ""),
            path=path,
        )
        got["face"] = OUTER
        return got
    if action in INNER_ONLY:
        return {
            "success": False,
            "face": OUTER,
            "error": f"主外没有本地历史能力（{action}）；这类操作只对 main 内的 vault 有效",
        }
    return {"success": False, "face": OUTER, "error": f"主外不支持的动作: {action}"}


# ---------------------------------------------------------------- 唯一入口
def route(action: str, payload: dict | None = None) -> dict:
    """面板 / TUI / agent 都只调这一个函数。

    返回里永远带 face（inner/outer），调用方据此决定 UI 文案与风险级别。
    """
    payload = dict(payload or {})
    action = (action or "").strip()

    if action in INNER_ONLY:
        path = payload.get("path") or inner_root()
        if face_of(path) == OUTER:
            if action == "show":  # 只读，可以用内核去看任意仓库，不改任何东西
                try:
                    return {
                        "success": True,
                        "face": OUTER,
                        "degraded": "inner-readonly",
                        "text": Repo.open(path).show(payload.get("rev", "HEAD")),
                    }
                except GitError as exc:
                    return {"success": False, "face": OUTER, "error": str(exc)}
            return {
                "success": False,
                "face": OUTER,
                "error": f"主外没有本地历史能力（{action}）；这类操作只在主内库 {inner_root()} 上有效",
            }
        return _run_inner(action, payload)
    if action in OUTER_ONLY:
        return _run_outer(action, payload)
    if action in SHARED:
        path = payload.get("path") or os.getcwd()
        if face_of(path) == INNER:
            return _run_inner(action, payload)
        return _run_outer(action, payload)
    return {"success": False, "face": "none", "error": f"未知 git 操作: {action}"}


def describe() -> dict:
    """给 /help、面板标题、agent 提示词用的自描述。"""
    return {
        "inner": {
            "impl": "REA 逆向内核（butler_git）",
            "root": inner_root(),
            "actions": sorted(INNER_ONLY | SHARED),
            "needs_git": False,
        },
        "outer": {
            "impl": "第一版 git_tools",
            "actions": sorted(OUTER_ONLY | SHARED),
            "needs_git": True,
            "git_available": git_available(),
        },
    }
