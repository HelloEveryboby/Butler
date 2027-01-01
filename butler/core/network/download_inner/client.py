"""下载内核（Go 引擎 + TypeScript 协议层）的 Python 门面。

分工（与 ``butler/core/network/download_manager`` 不冲突）：

- 这里 = **主内**：确定性、可控断点续传、入口目录白名单，管内部资产的拉取；
- ``download_manager``（aria2 + RPC）= **主外**：用户可见的下载任务、BT/Magnet 等。

本模块只说 MDXP（JSON-RPC 2.0 over ``POST /mdxp``），不关心引擎内部实现。
协议字段名、状态枚举都照官方 ``@motrix/mdxp`` 契约：``taskId``（不是 id）、
``queued|downloading|paused|completed|error``。写错一个名字服务端会直接 -32602。

用法::

    from butler.core.network.download_inner.client import MdxpClient

    c = MdxpClient("127.0.0.1:18199", token="...")
    task = c.add("https://example.com/a.bin", "/tmp/dl")
    done = c.wait(task["id"], timeout=600)
    print(done["status"], done["finalPath"])
"""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
import uuid
from typing import Any

PROTOCOL_VERSION = "1.0"
CLIENT_NAME = "butler-download-inner"
CLIENT_VERSION = "0.1.0"


class MdxpError(RuntimeError):
    """协议或传输层错误；``code`` 保留 JSON-RPC 错误码（如 -32602）。"""

    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


class MdxpClient:
    def __init__(self, addr: str = "127.0.0.1:18199", token: str = "", timeout: float = 30.0):
        base = addr if addr.startswith(("http://", "https://")) else f"http://{addr}"
        self.base = base.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.session = f"butler-{uuid.uuid4().hex[:12]}"
        self._seq = 0
        self._ready = False

    # ---------- 传输 ----------
    def call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        if not self._ready and method != "motrix/initialize":
            self._initialize()
        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": method,
            "params": params or {},
        }
        body = json.dumps(payload).encode()
        req = urllib.request.Request(
            f"{self.base}/mdxp",
            data=body,
            headers={
                "content-type": "application/json",
                "x-mdxt-session": self.session,
                **({"authorization": f"Bearer {self.token}"} if self.token else {}),
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:  # 服务端 5xx
            raise MdxpError(f"{method} 失败: HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise MdxpError(f"连不上 MDXP 服务 {self.base}: {exc.reason}") from exc
        if not raw:
            return None
        try:
            reply = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise MdxpError(f"{method} 回包不是 JSON: {raw[:120]!r}") from exc
        err = reply.get("error")
        if err:
            raise MdxpError(f"{method}: {err.get('message')}", code=err.get("code"))
        return reply.get("result")

    def _next_id(self) -> int:
        self._seq += 1
        return self._seq

    def _initialize(self) -> dict[str, Any]:
        result = self.call(
            "motrix/initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "client": {
                    "kind": "cli",
                    "name": CLIENT_NAME,
                    "version": CLIENT_VERSION,
                    "locale": "zh-CN",
                    "pid": 0,
                    "host": socket.gethostname(),
                },
                "capabilities": {},
                "adapters": [],
            },
        )
        self._ready = True
        return result or {}

    # ---------- 任务 ----------
    def add(
        self,
        url: str,
        save_dir: str,
        *,
        filename: str | None = None,
        connections: int = 8,
        headers: dict[str, str] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "kind": "url",
            "saveDir": save_dir,
            "uris": [url],
            "connections": connections,
        }
        if filename:
            params["filename"] = filename
        if headers:
            params["headers"] = headers
        if idempotency_key:
            if len(idempotency_key) < 8:
                # 官方 schema 下界是 8，这里先说清楚，别等服务端 -32602
                raise MdxpError("idempotencyKey 至少 8 个字符（官方契约）")
            params["idempotencyKey"] = idempotency_key
        return self.call("download/add", params) or {}

    def get(self, task_id: str) -> dict[str, Any]:
        result = self.call("task/get", {"taskId": task_id}) or {}
        return result.get("task", {})

    def list(self, status: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if status:
            params["status"] = status
        return self.call("task/list", params) or {}

    def pause(self, task_id: str) -> None:
        self.call("task/pause", {"taskId": task_id})

    def resume(self, task_id: str) -> None:
        self.call("task/resume", {"taskId": task_id})

    def remove(self, task_id: str, delete_files: bool = False) -> None:
        self.call("task/remove", {"taskId": task_id, "deleteFiles": delete_files})

    def stats(self) -> dict[str, Any]:
        return self.call("stats/get", {}) or {}

    def wait(self, task_id: str, timeout: float = 600.0, interval: float = 0.5) -> dict[str, Any]:
        """轮询到完成/失败；返回最后一次任务快照。"""
        deadline = time.time() + timeout
        last: dict[str, Any] = {}
        while time.time() < deadline:
            last = self.get(task_id)
            if last.get("status") in ("completed", "error"):
                return last
            time.sleep(interval)
        raise MdxpError(f"等任务 {task_id} 超时（{timeout}s），最后状态 {last.get('status')}")


def is_available(addr: str = "127.0.0.1:18199", token: str = "", timeout: float = 1.5) -> bool:
    """MDXP 服务是否在跑；用于上层决定要不要拉起内核。"""
    try:
        with urllib.request.urlopen(
            f"{addr.rstrip('/')}/healthz" if addr.startswith("http") else f"http://{addr}/healthz",
            timeout=timeout,
        ) as resp:
            return resp.status == 200
    except Exception:
        return False
