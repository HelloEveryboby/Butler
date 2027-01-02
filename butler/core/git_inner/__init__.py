"""butler_git —— 把 REA 逆向出来的 Git 内核嵌进 Butler。

设计要点：
  · 进程内调用，不 fork、不 shell 出门找 git：Butler 是常驻进程，冷启动成本与它无关；
  · 所有会改仓库的操作都过 _LOCK + 临时 chdir，避免多屏并发时互相踩索引；
  · 失败统一抛 GitError（带退出码与 git 原话），不往调用方 stdout 里喷日志。
"""

from . import service
from .api import Commit, GitError, NothingToCommit, Repo, StatusEntry

__all__ = ["Commit", "GitError", "NothingToCommit", "Repo", "StatusEntry", "service"]
__version__ = "0.2.0"
