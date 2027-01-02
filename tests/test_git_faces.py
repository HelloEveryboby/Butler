"""主内 / 主外 分工契约（pytest 版）。

主内 = Butler 自己目录（vault/记忆/配置）的库级历史，用逆向内核，不需要系统 git；
主外 = 用户项目与远程（push/PR/worktree），用第一版 git_tools，必须装 git。
归属只看路径：落在 BUTLER_INNER_VAULT 之下归主内，其余归主外。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from butler.core import git_faces as faces  # noqa: E402


class _FakeOuter:
    """替身：只记录被调到哪一步，用来验证路由有没有把活派给主外。"""

    def __init__(self):
        self.called = []

    def is_git_repo(self, path=""):
        self.called.append("is_git_repo")
        return True

    def get_status(self, path=""):
        self.called.append("get_status")

        class _S:
            def to_dict(self):
                return {
                    "branch": "main",
                    "is_clean": True,
                    "modified": [],
                    "added": [],
                    "deleted": [],
                    "untracked": [],
                    "ahead": 0,
                    "behind": 0,
                }

        return _S()

    def push(self, **kw):
        self.called.append("push")
        return {"success": True}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    vault = tmp_path / "data" / "vault"
    proj = tmp_path / "proj"
    vault.mkdir(parents=True)
    proj.mkdir()
    monkeypatch.setenv("BUTLER_INNER_VAULT", str(vault))
    fake = _FakeOuter()
    monkeypatch.setattr(faces, "_load_outer", lambda: fake)
    return {"vault": str(vault), "proj": str(proj), "fake": fake}


def test_face_of(env):
    assert faces.face_of(env["vault"]) == faces.INNER
    assert faces.face_of(os.path.join(env["vault"], "memory")) == faces.INNER
    assert faces.face_of(env["proj"]) == faces.OUTER


def test_inner_snapshot_and_status_shape(env):
    vault = env["vault"]
    with open(os.path.join(vault, "today.md"), "w") as fh:
        fh.write("一\n")
    r = faces.route("snapshot", {"path": vault, "message": "初"})
    assert r["success"] and r["face"] == faces.INNER and len(r["commit_hash"]) == 40

    with open(os.path.join(vault, "today.md"), "w") as fh:
        fh.write("二\n")
    with open(os.path.join(vault, "new.md"), "w") as fh:
        fh.write("新\n")
    st = faces.route("status", {"path": vault})
    for key in ("branch", "is_clean", "modified", "added", "deleted", "untracked"):
        assert key in st  # 与 GitStatus.to_dict() 同键，面板不用改
    assert st["is_clean"] is False
    assert "today.md" in st["modified"]
    assert "new.md" in st["untracked"]
    assert any(e["summary"] == "已修改" for e in st["entries"])


def test_inner_commit_maps_to_snapshot(env):
    vault = env["vault"]
    with open(os.path.join(vault, "a.txt"), "w") as fh:
        fh.write("x\n")
    r = faces.route("commit", {"path": vault, "message": "从面板提交"})
    assert r["success"] and r["face"] == faces.INNER and r["unchanged"] is False
    assert faces.route("commit", {"path": vault, "message": "没变化"})["unchanged"] is True


def test_inner_refuses_push(env):
    r = faces.route("push", {"path": env["vault"]})
    assert r["success"] is False
    assert "主内不做" in r["error"]
    assert env["fake"].called == []


def test_inner_refuses_outside_root(env):
    r = faces.route("snapshot", {"path": env["proj"], "message": "x"})
    assert r["success"] is False
    assert "只在主内库" in r["error"]


def test_inner_diff_and_log(env):
    vault = env["vault"]
    with open(os.path.join(vault, "a.txt"), "w") as fh:
        fh.write("one\n")
    faces.route("snapshot", {"path": vault, "message": "第一版"})
    with open(os.path.join(vault, "a.txt"), "w") as fh:
        fh.write("two\n")
    d = faces.route("diff", {"path": vault})
    assert d["files"][0]["file_path"] == "a.txt"
    assert (d["total_additions"], d["total_deletions"]) == (1, 1)
    lg = faces.route("log", {"path": vault, "limit": 5})
    assert [c["message"] for c in lg["commits"]] == ["第一版"]


def test_inner_rollback_and_restore(env):
    vault = env["vault"]
    path = os.path.join(vault, "a.txt")
    with open(path, "w") as fh:
        fh.write("v1\n")
    faces.route("snapshot", {"path": vault, "message": "v1"})
    with open(path, "w") as fh:
        fh.write("v2\n")
    faces.route("snapshot", {"path": vault, "message": "v2"})
    assert faces.route("rollback", {"path": vault, "rev": "HEAD~1"})["success"]
    assert Path(path).read_text().strip() == "v1"
    os.remove(path)
    assert faces.route("restore", {"path": vault, "rev": "HEAD", "paths": ["a.txt"]})["success"]
    assert Path(path).read_text().strip() == "v1"


def test_outer_refuses_history_actions(env):
    r = faces.route("restore", {"path": env["proj"], "rev": "HEAD", "paths": ["a"]})
    assert r["success"] is False
    assert "主外没有本地历史能力" in r["error"]


def test_shared_actions_follow_scope(env):
    st = faces.route("status", {"path": env["proj"]})
    assert st["face"] == faces.OUTER
    assert env["fake"].called.count("get_status") == 1
    assert faces.route("status", {"path": env["vault"]})["face"] == faces.INNER
    assert env["fake"].called.count("get_status") == 1  # 主内那次没碰主外


def test_outer_without_git_degrades_readonly(env, monkeypatch):
    proj = env["proj"]
    genv = dict(
        os.environ,
        GIT_AUTHOR_NAME="B",
        GIT_AUTHOR_EMAIL="b@l",
        GIT_COMMITTER_NAME="B",
        GIT_COMMITTER_EMAIL="b@l",
    )
    subprocess.run(["git", "init", "-q", "-b", "main", proj], env=genv, check=True)
    with open(os.path.join(proj, "f.txt"), "w") as fh:
        fh.write("hi\n")
    subprocess.run(["git", "-C", proj, "add", "-A"], env=genv, check=True)
    subprocess.run(["git", "-C", proj, "commit", "-qm", "one"], env=genv, check=True)
    with open(os.path.join(proj, "f.txt"), "w") as fh:
        fh.write("bye\n")

    monkeypatch.setattr(faces, "git_available", lambda: False)
    st = faces.route("status", {"path": proj})
    assert st["success"] and st["face"] == faces.OUTER
    assert st["degraded"] == "inner-readonly"
    assert "f.txt" in st["modified"]  # 内核读得对，不会像旧版那样读成 .txt

    r = faces.route("commit", {"path": proj, "message": "x"})
    assert r["success"] is False  # 写类动作不许假装成功
    assert "未安装 git" in r["error"]


def test_unknown_action(env):
    r = faces.route("rebase", {})
    assert r["success"] is False and "未知" in r["error"]
