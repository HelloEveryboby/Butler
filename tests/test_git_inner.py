"""主内内核（butler/core/git_inner）的嵌入层验收：仍然让真 git 当裁判。

覆盖：
  1 快照 → git fsck 通过、git 认为工作区干净
  2 状态识别（改/删/新增/冲突）
  3 历史顺序与内容
  4 单个文件回滚（不动 HEAD）
  5 整库回滚
  6 IPC 服务往返（面板/TUI/桌面壳的实际调用路径）
  7 并发快照不踩索引
  8 库边界：vault 嵌在项目里也自成一库，绝不污染外层历史

跑法：pytest tests/test_git_inner.py
"""

import contextlib
import os
import shutil
import subprocess
import tempfile
import threading
import unittest

from butler.core.git_inner import GitError, NothingToCommit, Repo
from butler.core.git_inner.service import Client, Service

ENV = dict(
    os.environ,
    GIT_AUTHOR_NAME="Butler Bot",
    GIT_AUTHOR_EMAIL="butler@example.com",
    GIT_COMMITTER_NAME="Butler Bot",
    GIT_COMMITTER_EMAIL="butler@example.com",
    GIT_CONFIG_NOSYSTEM="1",
    HOME=tempfile.mkdtemp(prefix="butler-git-home-"),
)


def git(cwd, *args):
    p = subprocess.run(["git"] + list(args), cwd=cwd, env=ENV, capture_output=True)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def write(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="butler-git-test-")
        self.repo_path = os.path.join(self.root, "vault")
        self.repo = Repo.init(self.repo_path, branch="main")
        write(os.path.join(self.repo_path, "notes.md"), "第一版\n")
        write(os.path.join(self.repo_path, "conf/app.yaml"), "mode: idle\n")
        self.repo.snapshot("初始快照")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def assertGitClean(self):
        code, out, err = git(self.repo_path, "status", "--porcelain")
        self.assertEqual(out.strip(), "", f"git 认为工作区不干净：{out!r}{err}")

    def assertFsck(self):
        code, out, err = git(self.repo_path, "fsck", "--strict")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), "", out)


class TestSnapshot(Base):
    def test_snapshot_creates_commit_git_can_read(self):
        write(os.path.join(self.repo_path, "notes.md"), "第一版\n第二版\n")
        sha = self.repo.snapshot("改笔记")
        self.assertTrue(sha and len(sha) == 40)
        self.assertEqual(self.repo.rev_parse("HEAD"), sha)
        self.assertGitClean()
        self.assertFsck()
        code, out, _ = git(self.repo_path, "show", "--stat", "--oneline", sha)
        self.assertEqual(code, 0)
        self.assertIn("改笔记", out)

    def test_snapshot_is_idempotent(self):
        with self.assertRaises(NothingToCommit):
            self.repo.snapshot("没有变化")
        self.assertEqual(len(self.repo.log()), 1)

    def test_checkpoint_keeps_snapshot_even_on_error(self):
        write(os.path.join(self.repo_path, "notes.md"), "危险的改动\n")
        with self.assertRaises(RuntimeError), self.repo.checkpoint("改之前") as guard:
            self.assertTrue(guard.sha)
            raise RuntimeError("agent 中途失败")
        self.assertGitClean()
        self.assertEqual(len(self.repo.log()), 2)

    def test_nested_ignored_and_binary_files(self):
        write(os.path.join(self.repo_path, ".gitignore"), "*.tmp\n")
        write(os.path.join(self.repo_path, "junk.tmp"), "x\n")
        with open(os.path.join(self.repo_path, "blob.bin"), "wb") as fh:
            fh.write(bytes(range(256)))
        self.repo.snapshot("加二进制与忽略规则")
        self.assertGitClean()
        self.assertFsck()
        code, out, _ = git(self.repo_path, "ls-files")
        self.assertIn("blob.bin", out)
        self.assertNotIn("junk.tmp", out)


class TestStatus(Base):
    def test_status_codes(self):
        write(os.path.join(self.repo_path, "notes.md"), "改过\n")
        os.remove(os.path.join(self.repo_path, "conf/app.yaml"))
        write(os.path.join(self.repo_path, "new.txt"), "新文件\n")
        entries = {e.path: e for e in self.repo.status()}
        self.assertEqual(entries["notes.md"].work, "M")
        self.assertEqual(entries["conf/app.yaml"].work, "D")
        self.assertIn("new.txt", entries)
        self.assertTrue(self.repo.is_dirty())

    def test_status_matches_git_porcelain(self):
        write(os.path.join(self.repo_path, "notes.md"), "改过\n")
        write(os.path.join(self.repo_path, "new.txt"), "新文件\n")
        code, out, _ = git(self.repo_path, "status", "--porcelain")
        mine = [f"{e.index}{e.work} {e.path}" for e in self.repo.status()]
        self.assertEqual(sorted(mine), sorted(line for line in out.splitlines() if line))


class TestHistory(Base):
    def test_log_order_and_detail(self):
        write(os.path.join(self.repo_path, "notes.md"), "第二版\n")
        self.repo.snapshot("第二次")
        write(os.path.join(self.repo_path, "notes.md"), "第三版\n")
        self.repo.snapshot("第三次")
        log = self.repo.log(3)
        self.assertEqual([c.subject for c in log], ["第三次", "第二次", "初始快照"])
        detail = self.repo.commit_detail("HEAD")
        self.assertIn("第三次", detail["message"])
        self.assertEqual(len(detail["parents"]), 1)

    def test_diff_and_show(self):
        write(os.path.join(self.repo_path, "notes.md"), "第一版\n加一行\n")
        text = self.repo.diff()
        self.assertIn("diff --git a/notes.md b/notes.md", text)
        self.assertIn("+加一行", text)
        self.assertIn("notes.md", self.repo.show("HEAD"))


class TestRollback(Base):
    def test_restore_single_file_keeps_head(self):
        head = self.repo.head()
        write(os.path.join(self.repo_path, "notes.md"), "被改坏了\n")
        self.repo.restore(head, ["notes.md"])
        with open(os.path.join(self.repo_path, "notes.md"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "第一版\n")
        self.assertEqual(self.repo.head(), head)
        self.assertGitClean()

    def test_restore_reintroduces_deleted_file(self):
        head = self.repo.head()
        os.remove(os.path.join(self.repo_path, "conf/app.yaml"))
        self.repo.restore(head, ["conf/app.yaml"])
        self.assertTrue(os.path.exists(os.path.join(self.repo_path, "conf/app.yaml")))
        self.assertGitClean()

    def test_full_rollback(self):
        write(os.path.join(self.repo_path, "notes.md"), "第二版\n")
        first_sha = self.repo.snapshot("第二次")
        self.repo.rollback("HEAD~1", hard=True)
        with open(os.path.join(self.repo_path, "notes.md"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "第一版\n")
        code, out, _ = git(self.repo_path, "status", "--porcelain")
        self.assertEqual(out.strip(), "")
        self.assertNotEqual(self.repo.head(), first_sha)


class TestService(Base):
    def setUp(self):
        super().setUp()
        self.sock = os.path.join(tempfile.mkdtemp(prefix="butler-git-sock-"), "git.sock")
        self.svc = Service(self.repo_path, self.sock).start()

    def tearDown(self):
        self.svc.stop()
        super().tearDown()

    def test_roundtrip(self):
        with Client(self.sock) as cli:
            self.assertFalse(cli.call("is_dirty")["dirty"])
            write(os.path.join(self.repo_path, "notes.md"), "改过\n")
            st = cli.call("status")
            self.assertEqual([e["path"] for e in st], ["notes.md"])
            res = cli.call("snapshot", message="面板点了一下快照")
            self.assertTrue(res["changed"])
            self.assertEqual(cli.call("head")["head"], res["sha"])
            log = cli.call("log", limit=5)
            self.assertEqual(log[0]["subject"], "面板点了一下快照")
            write(os.path.join(self.repo_path, "notes.md"), "面板里又改了一行\n")
            self.assertIn("diff --git", cli.call("diff")["text"])
            self.assertEqual(cli.call("object_count")["loose"] > 0, True)

    def test_error_is_structured(self):
        with Client(self.sock) as cli:
            with self.assertRaises(GitError) as ctx:
                cli.call("rev_parse", rev="no-such-branch")
            self.assertIn("no-such-branch", str(ctx.exception))

    def test_second_snapshot_no_change(self):
        with Client(self.sock) as cli:
            res = cli.call("snapshot", message="没有变化")
            self.assertFalse(res["changed"])


class TestConcurrency(Base):
    def test_parallel_snapshots_do_not_corrupt_index(self):
        errors = []

        def worker(i):
            try:
                for k in range(3):
                    write(os.path.join(self.repo_path, f"w{i}.txt"), f"{i}-{k}\n")
                    with contextlib.suppress(NothingToCommit):
                        self.repo.snapshot(f"w{i} #{k}")
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [], errors)
        self.assertFsck()
        self.assertGitClean()


class TestRepoBoundary(unittest.TestCase):
    """主内库永远自成一库：嵌在外层仓库里也不认外层，绝不污染用户项目的提交历史。"""

    def test_vault_inside_project_keeps_own_history(self):
        with tempfile.TemporaryDirectory() as d:
            outer = Repo.init(os.path.join(d, "proj"))
            with open(os.path.join(outer.path, "a.txt"), "w") as fh:
                fh.write("outer\n")
            outer.snapshot("外层自己的提交")
            outer_head = outer.head()

            vault_path = os.path.join(outer.path, "data", "vault")
            vault = Repo.open_or_init(vault_path)
            self.assertEqual(vault.path, os.path.abspath(vault_path))
            self.assertTrue(os.path.isdir(os.path.join(vault_path, ".git")))

            with open(os.path.join(vault_path, "today.md"), "w") as fh:
                fh.write("vault\n")
            vault.snapshot("vault 的提交")

            # 外层仓库的 HEAD 一点没动，a.txt 也没被碰
            self.assertEqual(Repo.open(outer.path).head(), outer_head)
            self.assertEqual(len(Repo.open_or_init(outer.path, exact=False).log(10)), 1)
            self.assertEqual(len(vault.log(10)), 1)

    def test_exact_false_still_follows_parent(self):
        with tempfile.TemporaryDirectory() as d:
            outer = Repo.init(os.path.join(d, "proj"))
            sub = os.path.join(d, "proj", "pkg")
            os.makedirs(sub)
            repo = Repo.open_or_init(sub, exact=False)
            self.assertEqual(repo.path, os.path.abspath(outer.path))

    def test_allow_nested_false_refuses(self):
        with tempfile.TemporaryDirectory() as d:
            Repo.init(os.path.join(d, "proj"))
            with self.assertRaises(GitError):
                Repo.init(os.path.join(d, "proj", "data", "vault"), allow_nested=False)
