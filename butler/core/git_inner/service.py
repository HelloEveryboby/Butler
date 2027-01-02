"""butler_git.service —— 本地 IPC：面板第七屏 / TUI / 桌面壳共用同一个仓库句柄。

协议：Unix domain socket，一行一个 JSON。

  请求   {"id": 7, "op": "snapshot", "args": {"message": "改骑行播报前"}}
  应答   {"id": 7, "ok": true, "result": {"sha": "9f1c..."}}
  失败   {"id": 7, "ok": false, "error": {"code": 128, "message": "..."}}

为什么不让每个外壳自己开进程：索引是单个文件，多进程并发 add 会互相踩 .git/index.lock，
所以一个仓库只留一个写者，其余全走这条 socket。
"""

import contextlib
import json
import os
import socket
import threading

from .api import GitError, NothingToCommit, Repo

OPS = (
    "status",
    "snapshot",
    "log",
    "show",
    "diff",
    "restore",
    "rollback",
    "head",
    "branches",
    "rev_parse",
    "commit_detail",
    "object_count",
    "is_dirty",
    "changed_files",
)


class Service:
    def __init__(self, repo_path, sock_path, init=False, branch="main"):
        self.repo = Repo.open_or_init(repo_path, branch=branch) if init else Repo.open(repo_path)
        self.sock_path = sock_path
        self._srv = None
        self._thread = None
        self._stop = threading.Event()

    # ------------------------------------------------------------ 调度
    def dispatch(self, op, args):
        if op == "status":
            return [
                {
                    "path": e.path,
                    "index": e.index,
                    "work": e.work,
                    "unmerged": e.unmerged,
                    "summary": e.summary,
                }
                for e in self.repo.status()
            ]
        if op == "snapshot":
            try:
                sha = self.repo.snapshot(
                    args.get("message", "snapshot"),
                    args.get("paths"),
                    bool(args.get("allow_empty")),
                )
            except NothingToCommit:
                return {"sha": self.repo.head(), "changed": False}
            return {"sha": sha, "changed": True}
        if op == "log":
            return [c.as_dict() for c in self.repo.log(int(args.get("limit", 20)))]
        if op == "show":
            return {"text": self.repo.show(args.get("rev", "HEAD"))}
        if op == "diff":
            return {
                "text": self.repo.diff(bool(args.get("cached")), args.get("rev"), args.get("paths"))
            }
        if op == "restore":
            self.repo.restore(args["rev"], args["paths"])
            return {"ok": True}
        if op == "rollback":
            self.repo.rollback(args["rev"], args.get("paths"), bool(args.get("hard")))
            return {"head": self.repo.head()}
        if op == "head":
            return {"head": self.repo.head()}
        if op == "branches":
            return {"branches": self.repo.branches()}
        if op == "rev_parse":
            return {"sha": self.repo.rev_parse(args.get("rev", "HEAD"))}
        if op == "commit_detail":
            return self.repo.commit_detail(args.get("rev", "HEAD"))
        if op == "object_count":
            loose, packed = self.repo.object_count()
            return {"loose": loose, "packed": packed}
        if op == "is_dirty":
            return {"dirty": self.repo.is_dirty()}
        if op == "changed_files":
            return {"paths": self.repo.changed_files()}
        raise GitError(2, f"unknown op: {op}")

    def handle_line(self, line):
        try:
            req = json.loads(line)
        except ValueError:
            return {
                "id": None,
                "ok": False,
                "error": {"code": 2, "message": "bad json"},
            }
        rid = req.get("id")
        op = req.get("op")
        args = req.get("args") or {}
        if op not in OPS:
            return {
                "id": rid,
                "ok": False,
                "error": {"code": 2, "message": f"unknown op: {op}"},
            }
        try:
            return {"id": rid, "ok": True, "result": self.dispatch(op, args)}
        except GitError as exc:
            return {
                "id": rid,
                "ok": False,
                "error": {"code": exc.code, "message": str(exc), "stderr": exc.stderr},
            }
        except (KeyError, TypeError, ValueError) as exc:
            return {
                "id": rid,
                "ok": False,
                "error": {"code": 2, "message": f"bad args: {exc}"},
            }

    # ------------------------------------------------------------ 服务
    def _serve_conn(self, conn):
        fh = conn.makefile("rwb")
        try:
            for raw in fh:
                if not raw.strip():
                    continue
                resp = self.handle_line(raw.decode("utf-8"))
                fh.write((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
                fh.flush()
        finally:
            try:
                fh.close()
            finally:
                conn.close()

    def start(self):
        if os.path.exists(self.sock_path):
            os.unlink(self.sock_path)
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(self.sock_path)
        os.chmod(self.sock_path, 0o600)
        srv.listen(16)
        self._srv = srv

        def loop():
            srv.settimeout(0.5)
            while not self._stop.is_set():
                try:
                    conn, _ = srv.accept()
                except TimeoutError:
                    continue
                except OSError:
                    break
                threading.Thread(target=self._serve_conn, args=(conn,), daemon=True).start()

        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        if self._srv is not None:
            with contextlib.suppress(OSError):
                self._srv.close()
        if os.path.exists(self.sock_path):
            with contextlib.suppress(OSError):
                os.unlink(self.sock_path)


class Client:
    """外壳侧用的同步客户端：一条长连接、请求-应答一一对应。"""

    def __init__(self, sock_path, timeout=10.0):
        self.sock_path = sock_path
        self._conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._conn.settimeout(timeout)
        self._conn.connect(sock_path)
        self._fh = self._conn.makefile("rwb")
        self._lock = threading.Lock()
        self._seq = 0

    def call(self, op, **args):
        with self._lock:
            self._seq += 1
            rid = self._seq
            self._fh.write(
                (json.dumps({"id": rid, "op": op, "args": args}, ensure_ascii=False) + "\n").encode(
                    "utf-8"
                )
            )
            self._fh.flush()
            raw = self._fh.readline()
        if not raw:
            raise GitError(1, "service closed the connection")
        resp = json.loads(raw.decode("utf-8"))
        if not resp.get("ok"):
            err = resp.get("error") or {}
            raise GitError(
                err.get("code", 1),
                err.get("message", "unknown error"),
                stderr=err.get("stderr", ""),
            )
        return resp.get("result")

    def close(self):
        try:
            self._fh.close()
        finally:
            self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
