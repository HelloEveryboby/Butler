"""Chaquopy entrypoint for the embedded Butler core.

The workspace is expected to contain the Python core extracted from core.zip:
    <workspace>/butler/core/api.py
    <workspace>/package/...
    <workspace>/config/config.yaml

This module only wires paths and environment, then starts the existing
FastAPI app from butler.core.api. It does not re-implement any core logic.
"""

from __future__ import annotations

import json
import os
import sys
import threading

_state = {"server": None, "thread": None, "port": 8787}

# core.zip 必须带齐这些目录，才算「整体搬进来」；缺任何一个都是不完整的运行时。
REQUIRED_ROOTS = ("butler", "package", "programs", "skills", "config")


def _missing_roots(workspace: str) -> list[str]:
    return [name for name in REQUIRED_ROOTS if not os.path.isdir(os.path.join(workspace, name))]


def _ensure_workspace(workspace: str) -> None:
    for relative in ("config", "data", "logs", "skills"):
        os.makedirs(os.path.join(workspace, relative), exist_ok=True)

    config_path = os.path.join(workspace, "config", "config.yaml")
    if not os.path.exists(config_path):
        # Minimal config; api_gateway values are also forced through env vars below.
        with open(config_path, "w", encoding="utf-8") as handle:
            handle.write(
                "api_gateway:\n"
                "  host: 127.0.0.1\n"
                "  port: 8787\n"
                "  use_ssl: false\n"
                "ui:\n"
                "  confirm_enabled: true\n"
                "  confirm_timeout_seconds: 120\n"
                "  timezone: Asia/Shanghai\n"
                "agent:\n"
                "  provider: deepseek\n"
                "  permission_mode: default\n"
            )


def start(
    workspace: str,
    token: str,
    port: int = 8787,
    provider: str = "",
    model: str = "",
    base_url: str = "",
    local_first: bool = True,
    runtime_path: str = "",
):
    """Start uvicorn on 127.0.0.1:port and return a JSON string."""
    global _state
    try:
        workspace = os.path.abspath(workspace)
        _ensure_workspace(workspace)

        missing = _missing_roots(workspace)
        if missing:
            return json.dumps(
                {
                    "ok": False,
                    "error": f"工作区不完整，缺少 {', '.join(missing)}；请重新下载完整资源包。",
                    "code": "incomplete_workspace",
                }
            )

        if workspace not in sys.path:
            sys.path.insert(0, workspace)
        os.chdir(workspace)

        os.environ["BUTLER_API_TOKEN"] = token
        os.environ["BUTLER_API_HOST"] = "127.0.0.1"
        os.environ["BUTLER_API_PORT"] = str(port)
        os.environ["BUTLER_API_USE_SSL"] = "false"
        os.environ["BUTLER_CONSOLE_LOG_LEVEL"] = "INFO"
        if provider:
            os.environ["AI_PROVIDER"] = provider
        if model:
            os.environ["MODEL_NAME"] = model
        if base_url:
            os.environ["API_BASE_URL"] = base_url
        os.environ["BUTLER_LOCAL_FIRST"] = "1" if local_first else "0"
        if runtime_path:
            # 已安装的运行时（Node 等）排在最前，随后的 subprocess 调用能直接找到。
            os.environ["PATH"] = runtime_path + os.pathsep + os.environ.get("PATH", "")
            os.environ["BUTLER_RUNTIME_PATH"] = runtime_path

        # Import after the environment is in place: config_loader is a module global.
        import uvicorn

        from butler.core.api import app

        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=int(port),
            log_level="info",
            log_config=None,
            access_log=True,
        )
        server = uvicorn.Server(config)
        _state["server"] = server
        _state["port"] = int(port)
        thread = threading.Thread(target=server.run, name="butler-core", daemon=True)
        _state["thread"] = thread
        thread.start()

        return json.dumps(
            {
                "ok": True,
                "token": token,
                "url": f"http://127.0.0.1:{int(port)}",
                "workspace": workspace,
            }
        )
    except Exception as exc:  # noqa: BLE001 - surface the real import/start error to Kotlin
        return json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"})


def stop():
    server = _state.get("server")
    if server is not None:
        server.should_exit = True
    thread = _state.get("thread")
    if thread is not None and thread.is_alive():
        thread.join(timeout=10)
    _state["server"] = None
    _state["thread"] = None
    return json.dumps({"ok": True})
