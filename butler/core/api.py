import hmac
import logging
import os
import threading
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import RedirectResponse, Response

from butler.core.e2e_crypto import (
    E2EError,
    decrypt_payload,
    encrypt_payload,
    envelope_key_id,
    is_envelope,
)
from butler.core.sec_utils.certs import generate_self_signed_cert
from butler.core.secret_vault import secret_vault
from butler.core.sensing_api import sensing_api
from package.core_utils.config_loader import config_loader

logger = logging.getLogger("APIGateway")

app = FastAPI(
    title="Butler Secure API Gateway",
    description="Secured, asynchronous REST API Gateway for the Butler Automation system.",
    version="2.0.0",
)

# 1. Bearer Token Authentication Scheme
security_scheme = HTTPBearer()


def _expected_api_token() -> str | None:
    """从 SecretVault / 环境变量 / data/api_token 读取 Bearer token。"""
    try:
        from butler.core.api_token import read_api_token

        return read_api_token()
    except Exception as exc:  # noqa: BLE001
        logger.warning("读取网关令牌失败: %s", exc)
        return os.getenv("BUTLER_API_TOKEN") or None


def verify_api_token(  # noqa: B008 - FastAPI 依赖注入就用默认值语法
    credentials: HTTPAuthorizationCredentials = Depends(security_scheme),  # noqa: B008
):
    """Verifies the REST API Bearer token against SecretVault or env."""
    token = credentials.credentials
    expected_token = _expected_api_token()
    if not expected_token:
        logger.error("REST API token is not configured (SecretVault / BUTLER_API_TOKEN).")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="API token is not configured."
        )

    if not hmac.compare_digest(str(token), str(expected_token)):
        logger.warning("Unauthorized REST API request attempted.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return token


# 2. Gateway configuration (config.yaml -> api_gateway, env vars override)
def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def load_gateway_settings() -> dict[str, Any]:
    """读取 api_gateway 配置，失败时回退到安全默认值。"""
    raw: dict[str, Any] = {}
    try:
        loaded = config_loader.get("api_gateway", {}) or {}
        if isinstance(loaded, dict):
            raw = dict(loaded)
    except Exception as e:  # noqa: BLE001
        logger.warning("读取 api_gateway 配置失败，使用默认值: %s", e)

    cors = raw.get("cors_origins") or [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "https://localhost:3000",
        "https://127.0.0.1:3000",
    ]
    if isinstance(cors, str):
        cors = [item.strip() for item in cors.split(",") if item.strip()]

    return {
        "host": os.getenv("BUTLER_API_HOST") or raw.get("host") or "127.0.0.1",
        "port": int(os.getenv("BUTLER_API_PORT") or raw.get("port") or 5001),
        "use_ssl": _as_bool(os.getenv("BUTLER_API_USE_SSL"), _as_bool(raw.get("use_ssl"), True)),
        "ssl_certfile": raw.get("ssl_certfile") or None,
        "ssl_keyfile": raw.get("ssl_keyfile") or None,
        "cors_origins": list(cors),
        "e2e_enabled": _as_bool(
            os.getenv("BUTLER_API_E2E"), _as_bool(raw.get("e2e_enabled"), True)
        ),
        "e2e_ttl_seconds": max(
            1, int(os.getenv("BUTLER_API_E2E_TTL") or raw.get("e2e_ttl_seconds") or 300)
        ),
        "max_body_mb": max(1, int(raw.get("max_body_mb") or 16)),
    }


GATEWAY_SETTINGS = load_gateway_settings()
E2E_ENABLED = bool(GATEWAY_SETTINGS["e2e_enabled"])
E2E_TTL_SECONDS = int(GATEWAY_SETTINGS["e2e_ttl_seconds"])

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(GATEWAY_SETTINGS["cors_origins"]),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# 3. Custom HTTP Protection Headers Middleware
class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response: Response = await call_next(request)
        path = request.url.path
        if path.startswith("/ui/music"):
            # 音乐播放器要被面板第七屏用 iframe 嵌进来，所以这里只允许同源框架；
            # 其余页面仍然 DENY。用 frame-ancestors 明确写死，不靠 X-Frame-Options 兜底。
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
                "style-src 'self'; script-src 'self'; frame-ancestors 'self'"
            )
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
        else:
            response.headers["Content-Security-Policy"] = "default-src 'self'"
            response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        return response


app.add_middleware(SecurityHeadersMiddleware)

# 4. 定时任务控制台（构建产物入库，无需 Node 运行时即可访问 /ui/schedule）
SCHEDULE_UI_DIR = Path(__file__).resolve().parent / "system" / "schedule_ui"
if SCHEDULE_UI_DIR.is_dir():
    app.mount(
        "/ui/schedule",
        StaticFiles(directory=str(SCHEDULE_UI_DIR), html=True),
        name="schedule-ui",
    )
else:  # pragma: no cover - 只在裁剪过的发行包里出现
    logger.warning(f"定时任务控制台静态目录不存在：{SCHEDULE_UI_DIR}")

# 五屏面板（今日/对话/活动/记忆/账单），同样是构建产物入库，不装 Node 也能用
UI_APP_DIR = Path(__file__).resolve().parent / "system" / "ui_app"
if UI_APP_DIR.is_dir():
    app.mount(
        "/ui/app",
        StaticFiles(directory=str(UI_APP_DIR), html=True),
        name="ui-app",
    )

    @app.get("/", include_in_schema=False)
    def _root_to_app():
        """根路径直接送到面板，不再让用户猜端口后面该加什么。"""
        return RedirectResponse(url="/ui/app/")
else:  # pragma: no cover
    logger.warning(f"面板静态目录不存在：{UI_APP_DIR}")

# 音乐播放器：面板第七屏与桌面窗口加载的是同一份 ui/，不各写一套
MUSIC_UI_DIR = Path(__file__).resolve().parent / "music" / "ui"
if MUSIC_UI_DIR.is_dir():
    app.mount("/ui/music", StaticFiles(directory=str(MUSIC_UI_DIR), html=True), name="music-ui")
else:  # pragma: no cover
    logger.warning(f"音乐界面目录不存在：{MUSIC_UI_DIR}")

# 音乐内核的 REST 路由（/api/music/*）。单独 try：音乐不可用不能拖垮整个网关
try:
    from butler.core.music.router import MusicCorsMiddleware
    from butler.core.music.router import router as _music_router

    app.include_router(_music_router)
    # 只给 /api/music/* 加跨域：离线单文件版（file://）连回来当客户端用
    app.add_middleware(MusicCorsMiddleware)
except Exception as _music_exc:  # noqa: BLE001 - 只在裁剪包里出现
    logger.warning(f"音乐路由未启用：{_music_exc}")


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    """按 Content-Length 拒绝超大请求体（配置项 max_body_mb）。"""

    def __init__(self, app, max_bytes: int):
        super().__init__(app)
        self.max_bytes = max(1, int(max_bytes))

    async def dispatch(self, request, call_next):
        length = request.headers.get("content-length")
        if length:
            try:
                too_large = int(length) > self.max_bytes
            except ValueError:
                too_large = False
            if too_large:
                return Response(
                    content='{"detail":"request body too large"}',
                    status_code=413,
                    media_type="application/json",
                )
        return await call_next(request)


app.add_middleware(
    BodySizeLimitMiddleware,
    max_bytes=int(GATEWAY_SETTINGS["max_body_mb"]) * 1024 * 1024,
)

# 4. REST API Routes


@app.get("/healthz")
def liveness_probe():
    """存活探针：仅检查进程是否运行，无需认证。"""
    return {"status": "ok", "service": "butler-api", "version": "2.0.0"}


@app.get("/readyz")
def readiness_probe():
    """
    就绪探针：检查所有关键依赖是否可用，无需认证。
    返回 degraded 状态而非 500，允许外部编排器做渐进式决策。
    """
    deps = {}
    overall = "ready"

    # 检查 SecretVault
    try:
        vault_unlocked = bool(getattr(secret_vault, "_master_key", None))
        deps["secret_vault"] = "unlocked" if vault_unlocked else "locked"
        if not vault_unlocked:
            overall = "degraded"
    except Exception:
        deps["secret_vault"] = "error"
        overall = "degraded"

    # 检查 NLU Service
    try:
        from butler.core.nlu_service import NLUService

        deps["nlu_service"] = "available" if NLUService.api_available else "unavailable"
        if not NLUService.api_available:
            overall = "degraded"
    except Exception:
        deps["nlu_service"] = "error"
        overall = "degraded"

    # 检查 Runner Server
    try:
        from butler.core.runner_server import runner_server

        deps["runner_server"] = "running" if runner_server.is_running else "stopped"
    except Exception:
        deps["runner_server"] = "unknown"

    # 检查 Intent Dispatcher 熔断器状态
    try:
        from butler.core.intent_dispatcher import intent_registry

        metrics = intent_registry.get_metrics()
        tripped = [name for name, m in metrics.items() if m.get("failure", 0) > 0]
        deps["intent_circuit_breakers"] = "all_closed" if not tripped else f"tripped:{tripped}"
    except Exception:
        deps["intent_circuit_breakers"] = "unknown"

    return {"overall": overall, "dependencies": deps}


@app.get("/health")
def health_check():
    """Simple authenticated/unauthenticated health check."""
    return {"status": "ok", "service": "butler-api-gateway", "version": "2.0.0"}


@app.post("/sensor/data")
def post_sensor_data(data: dict, token: str = Depends(verify_api_token)):
    """
    Asynchronously parses JSON sensor data and forwards it to SensingAPI.
    Requires Bearer Token authentication.
    """
    if not sensing_api:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="SensingAPI is not initialized."
        )

    import json

    try:
        # Convert dict payload back to string to match process_sensor_data's interface
        data_str = json.dumps(data)
        sensing_api.process_sensor_data(data_str)
        return {"status": "success", "message": "Sensor data processed asynchronously"}
    except Exception as e:
        logger.error(f"Failed to process sensor data via REST API: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to process sensor data: {str(e)}",
        ) from e


# 5. Features API Routes


def _handle_schedule_feature(action: str, payload: dict) -> dict:
    """定时任务模块：任务 CRUD、运行记录、立即执行（见 butler/core/schedule_api.py）。"""
    from butler.core.schedule_api import handle_schedule_feature

    return handle_schedule_feature(action, payload)


def _handle_ui_feature(action: str, payload: dict) -> dict:
    """面板接口：今日 / 对话 / 活动 / 记忆 / 账单（见 butler/core/ui_api.py）。"""
    from butler.core.ui_api import handle_ui_feature

    return handle_ui_feature(action, payload)


def _dispatch_feature(module: str, action: str, payload: dict | None = None):
    """按模块分发功能调用；REST 与 E2E 端点共用。"""
    payload = payload or {}
    handlers = {
        "git": _handle_git_feature,
        "session": _handle_session_feature,
        "project": _handle_project_feature,
        "worktree": _handle_worktree_feature,
        "computer": _handle_computer_feature,
        "reading": _handle_reading_feature,
        "scanner": _handle_scanner_feature,
        "version": _handle_version_feature,
        "cmd": _handle_cmd_feature,
        "dsh": _handle_dsh_feature,
        "schedule": _handle_schedule_feature,
        "ui": _handle_ui_feature,
    }
    handler = handlers.get(module)
    if not handler:
        raise HTTPException(status_code=404, detail=f"未知模块: {module}")

    try:
        return handler(action, payload)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Features API 错误 [{module}/{action}]: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


def _encrypted_response(payload: Any, secret: str) -> dict[str, Any]:
    return encrypt_payload(payload, secret, context="rest", ttl=E2E_TTL_SECONDS)


@app.get("/api/e2e/info")
def e2e_info(token: str = Depends(verify_api_token)):
    """返回 E2E 能力与当前 token 的 key id（不泄露 token）。"""
    if not E2E_ENABLED:
        raise HTTPException(status_code=404, detail="E2E is disabled")
    return {
        "enabled": True,
        "version": 1,
        "alg": "AES-256-GCM",
        "ttl_seconds": E2E_TTL_SECONDS,
        "key_id": envelope_key_id(token),
    }


@app.post("/api/e2e/exec/{module}/{action:path}")
def e2e_exec(module: str, action: str, envelope: dict, token: str = Depends(verify_api_token)):
    """端到端加密的功能调用：请求/响应均为 AES-256-GCM 信封。"""
    if not E2E_ENABLED:
        raise HTTPException(status_code=404, detail="E2E is disabled")
    if not is_envelope(envelope):
        raise HTTPException(status_code=400, detail="请求不是有效的 E2E 信封")

    try:
        payload = decrypt_payload(envelope, token, context="rest", ttl=E2E_TTL_SECONDS)
    except E2EError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="E2E 载荷必须是 JSON 对象")

    try:
        result = _dispatch_feature(module, action, payload)
    except HTTPException as e:
        result = {"error": e.detail, "status": e.status_code}
    except Exception as e:  # noqa: BLE001
        result = {"error": str(e), "status": 500}

    return _encrypted_response(result, token)


@app.post("/api/features/{module}/{action:path}")
def features_api(
    module: str, action: str, payload: dict = None, token: str = Depends(verify_api_token)
):
    """
    功能中心统一 API 端点（明文 HTTP；需要端到端加密请用 /api/e2e/exec/...）。

    需要 Bearer token：这个入口能跑命令、改文件、发起对话，
    放在本机也不能裸奔。令牌用 ``butler open`` 拿。

    支持的模块：
    - ui: bootstrap, onboarding, settings/llm, settings/llm/save, settings/llm/clear,
          today, activity, activity/diff, activity/rewind,
          memory/list, memory/delete, memory/export, billing,
          chat/start, chat/poll, chat/stop, chat/history,
          approvals/list, approvals/respond
    - git: status, diff, commit, push, pr, branches, checkout, stage
    - session: modes, create, switch
    - project: list, add, remove, switch
    - worktree: list, create, prune
    - computer: screenshot, click, type, test_gui
    - schedule: meta, list, get, runs, create, update, control, run_now
    """
    return _dispatch_feature(module, action, payload)


def _handle_git_feature_legacy(action: str, payload: dict) -> dict:
    import os

    from butler.core.git_tools import git_tools

    cwd = os.getcwd()
    if not git_tools.is_git_repo(cwd):
        return {"success": False, "error": "当前目录不是 Git 仓库"}

    if action == "status":
        return git_tools.get_status(cwd).to_dict()
    elif action == "diff":
        staged = payload.get("staged", False)
        result = git_tools.get_diff(cwd, staged=staged)
        return result.to_dict()
    elif action == "stage":
        file = payload.get("file", ".")
        success = git_tools.stage_file(file, cwd)
        return {"success": success}
    elif action == "commit":
        message = payload.get("message", "更新")
        result = git_tools.commit(message, cwd)
        return result
    elif action == "push":
        result = git_tools.push(path=cwd)
        return result
    elif action == "pr":
        title = payload.get("title", "Butler PR")
        result = git_tools.create_pr(title, path=cwd)
        return result
    elif action == "branches":
        branches = git_tools.list_branches(cwd)
        return {"success": True, "branches": branches}
    elif action == "checkout":
        branch = payload.get("branch", "")
        create = payload.get("create", False)
        success = git_tools.checkout_branch(branch, cwd, create=create)
        return {"success": success}
    else:
        return {"success": False, "error": f"未知 Git 操作: {action}"}


# --- git faces: 主内/主外（由 butler-git/integration/apply.py 写入）---
def _handle_git_feature(action: str, payload: dict) -> dict:
    """Git 功能唯一入口：交给主内 / 主外的路由，不再在这里分叉。

    主内 = Butler 自己目录（vault/记忆/配置）的库级历史，用逆向内核，不需要系统 git；
    主外 = 用户项目与远程（push/PR/worktree），用第一版 git_tools，必须装 git。
    归属看路径：落在 BUTLER_INNER_VAULT（默认 DATA_DIR/vault）之下归主内，其余归主外。
    """
    try:
        from butler.core.git_faces import route
    except ImportError as exc:  # 主内没装好时不要连带把面板弄崩
        return {
            "success": False,
            "face": "none",
            "error": f"git_faces 未安装：{exc}（跑 butler-git/integration/apply.py）",
        }
    payload = dict(payload or {})
    payload.setdefault("path", os.getcwd())
    return route(action, payload)


def _handle_session_feature(action: str, payload: dict) -> dict:
    from butler.core.session_modes import SessionMode, session_mode_manager

    if action == "modes":
        return {"success": True, "modes": session_mode_manager.list_modes()}
    elif action == "create":
        import uuid

        session_id = str(uuid.uuid4())
        mode = payload.get("mode", "local")
        project_path = payload.get("project_path", os.getcwd())
        state = session_mode_manager.create_session(session_id, SessionMode(mode), project_path)
        return {"success": True, "session": state.config.to_dict()}
    elif action == "switch":
        session_id = payload.get("session_id", "")
        mode = payload.get("mode", "local")
        state = session_mode_manager.switch_mode(session_id, SessionMode(mode))
        return {"success": True, "session": state.config.to_dict()}
    else:
        return {"success": False, "error": f"未知会话操作: {action}"}


def _handle_project_feature(action: str, payload: dict) -> dict:
    from butler.core.project_manager import project_manager

    if action == "list":
        return {
            "success": True,
            "projects": [p.to_dict() for p in project_manager.list_projects()],
        }
    elif action == "add":
        name = payload.get("name", "")
        path = payload.get("path", "")
        project = project_manager.add_project(name, path)
        return {"success": True, "project": project.to_dict()}
    elif action == "remove":
        project_id = payload.get("project_id", "")
        success = project_manager.remove_project(project_id)
        return {"success": success}
    elif action == "switch":
        project_id = payload.get("project_id", "")
        project = project_manager.set_active_project(project_id)
        return {"success": bool(project), "project": project.to_dict() if project else None}
    else:
        return {"success": False, "error": f"未知项目操作: {action}"}


def _handle_worktree_feature(action: str, payload: dict) -> dict:
    import os

    from butler.core.git_tools import git_tools

    cwd = os.getcwd()
    if not git_tools.is_git_repo(cwd):
        return {"success": False, "error": "当前目录不是 Git 仓库"}

    if action == "list":
        worktrees = git_tools.list_worktrees(cwd)
        return {"success": True, "worktrees": [wt.to_dict() for wt in worktrees]}
    elif action == "create":
        branch_name = payload.get("branch_name", "")
        worktree_path = payload.get("worktree_path", "")
        result = git_tools.create_worktree(branch_name, worktree_path, path=cwd)
        return result
    elif action == "prune":
        result = git_tools.prune_worktrees(cwd)
        return result
    else:
        return {"success": False, "error": f"未知 Worktree 操作: {action}"}


def _handle_computer_feature(action: str, payload: dict) -> dict:
    """屏幕控制的前端入口，直接转发到 screen_tools 的真实实现。

    这里以前对 click / type 直接返回 ``success: True`` 却不做任何事，调用方
    会以为点过了。现在统一走 agent 用的同一套工具，没有图形环境就明确报错。
    """
    from butler.core.agent_runtime import screen_tools

    if action == "screenshot":
        return screen_tools._screenshot(payload)
    if action == "click":
        return screen_tools._click(payload)
    if action == "type":
        return screen_tools._type_text(payload)
    if action == "key":
        return screen_tools._press_key(payload)
    if action == "move":
        return screen_tools._move(payload)
    if action == "drag":
        return screen_tools._drag(payload)
    if action == "cursor":
        return screen_tools._cursor(payload)
    if action == "test_gui":
        return {
            "success": False,
            "error": "GUI 自动测试尚未实现，可用 screen_screenshot + screen_click 逐步操作",
        }
    return {"success": False, "error": f"未知计算机操作: {action}"}


# 6. Background Thread API Server Launcher
_reading_service = None


def _get_reading_service():
    global _reading_service
    if _reading_service is None:
        from butler.core.reading import ReadingService

        _reading_service = ReadingService()
    return _reading_service


def _handle_reading_feature(action: str, payload: dict) -> dict:
    from butler.core.reading.token_budget import explain_text
    from butler.core.reading.tts_edge import EdgeTTSEngine

    service = _get_reading_service()
    if action == "voices":
        return {"voices": EdgeTTSEngine().list_voices()}
    if action in ("explain_tokens", "tokens"):
        return explain_text(payload.get("text", ""), payload.get("name", "文本"))
    if action in ("play", "open"):
        if payload.get("text"):
            service.open_text(
                payload["text"],
                name=payload.get("name", "文本"),
                default_rate=payload.get("rate"),
            )
        else:
            service.open(
                payload.get("source") or payload.get("file"),
                default_rate=payload.get("rate"),
            )
        service.start_background(start=payload.get("start"), resume=bool(payload.get("resume")))
        return {"started": True, **service.status()}
    if action == "pause":
        service.pause()
        return {"paused": True}
    if action == "resume":
        service.resume()
        return {"resumed": True}
    if action == "stop":
        service.stop()
        return {"stopped": True}
    if action == "status":
        return service.status()
    raise ValueError(f"未知朗读动作: {action}")


def _handle_scanner_feature(action: str, payload: dict) -> dict:
    from package.document.scanner import (
        ocr_text,
        scan_from_camera,
        scan_images,
    )

    if action == "scan":
        paths = payload.get("paths") or payload.get("path")
        if isinstance(paths, str):
            paths = [paths]
        result = scan_images(
            paths,
            payload.get("out") or "scan_output.pdf",
            mode=payload.get("mode", "color"),
            keep_ink=bool(payload.get("keep_ink", True)),
            dpi=int(payload.get("dpi", 200)),
            correct=bool(payload.get("correct", True)),
        )
        if payload.get("ocr"):
            result["text"] = ocr_text(paths)
        return result
    if action == "camera":
        return scan_from_camera(
            payload.get("out") or "scan_camera.pdf",
            index=int(payload.get("camera", 0)),
            mode=payload.get("mode", "color"),
            keep_ink=bool(payload.get("keep_ink", True)),
            dpi=int(payload.get("dpi", 200)),
        )
    if action == "convert":
        from package.document.file_converter import convert_file

        target_format = str(payload.get("to", "pdf")).lstrip(".")
        target = str(payload["file"]).rsplit(".", 1)[0] + "." + target_format
        convert_file(payload["file"], target, str(__import__("pathlib").Path(target).parent))
        return {"output": target}
    raise ValueError(f"未知扫描动作: {action}")


def _handle_version_feature(action: str, payload: dict) -> dict:
    from butler.core.version_store import version_store

    target = payload.get("path") or payload.get("target")
    if action == "snapshot":
        return version_store.snapshot(target, message=payload.get("message", ""))
    if action in ("log", "list"):
        return {"versions": version_store.list_versions(target)}
    if action == "diff":
        return {"diff": version_store.diff(target, payload.get("from"), payload.get("to"))}
    if action == "restore":
        return {"restored": version_store.restore(target, payload.get("rev"))}
    if action == "prune":
        return version_store.prune(payload.get("keep"))
    raise ValueError(f"未知版本动作: {action}")


def _handle_cmd_feature(action: str, payload: dict) -> dict:
    from butler.core.command_recorder import CommandSpec, command_recorder

    if action in ("search", "lookup"):
        return {
            "commands": command_recorder.search(payload.get("query", "")),
            "combos": command_recorder.suggest_combo(payload.get("query", "")),
        }
    if action == "list":
        return {"commands": command_recorder.list_by_category(payload.get("category"))}
    if action == "stats":
        return command_recorder.stats()
    if action == "sync":
        return {"synced": command_recorder.sync_from_catalog()}
    if action == "promote":
        return {"promoted": command_recorder.promote(payload.get("min_count"))}
    if action == "record":
        argv = payload.get("argv") or []
        command_recorder.track(payload.get("name", ""), argv, source=payload.get("source", "api"))
        return {"recorded": payload.get("name")}
    if action == "upsert":
        command_recorder.upsert(CommandSpec(**payload))
        return {"saved": payload.get("name")}
    raise ValueError(f"未知命令动作: {action}")


def _handle_dsh_feature(action: str, payload: dict) -> dict:
    from butler.core import dsh_adapter
    from butler.core.plugin_bundle import get_plugin, list_plugins

    if action == "search":
        return {"plugins": dsh_adapter.search_market(payload.get("keyword", ""))}
    if action == "install":
        return dsh_adapter.install(
            payload["source"], name=payload.get("name"), force=bool(payload.get("force"))
        )
    if action == "list":
        return {"plugins": list_plugins()}
    if action == "info":
        return get_plugin(payload.get("name", "")) or {}
    if action == "enable":
        return {"enabled": dsh_adapter.set_enabled(payload["name"], True)}
    if action == "disable":
        return {"disabled": dsh_adapter.set_enabled(payload["name"], False)}
    raise ValueError(f"未知插件动作: {action}")


def _ensure_gateway_token() -> None:
    """启动时保证有令牌可校验；只在没有时生成，已存在不动。"""
    try:
        from butler.core.api_token import TOKEN_FILE, ensure_api_token

        ensure_api_token()
        logger.info("网关令牌就绪：%s（用 butler open 打开面板）", TOKEN_FILE)
    except Exception as exc:  # noqa: BLE001 - 没有令牌时接口返回 500，进程仍可跑
        logger.warning("准备网关令牌失败: %s", exc)


def run_api_server(host: str | None = None, port: int | None = None, use_ssl: bool | None = None):
    """Launches the FastAPI Gateway using uvicorn and api_gateway config."""
    _ensure_gateway_token()
    settings = load_gateway_settings()
    host = host or settings["host"]
    port = int(port or settings["port"])
    if use_ssl is None:
        use_ssl = bool(settings["use_ssl"])

    ssl_cert, ssl_key = None, None
    certfile = settings.get("ssl_certfile")
    keyfile = settings.get("ssl_keyfile")
    if use_ssl and certfile and keyfile and os.path.exists(certfile) and os.path.exists(keyfile):
        ssl_cert, ssl_key = certfile, keyfile
        logger.info("Using configured API SSL certificates: %s", certfile)
    elif use_ssl:
        try:
            ssl_cert, ssl_key = generate_self_signed_cert()
            logger.info("Using generated self-signed API certificate: %s", ssl_cert)
        except Exception as e:  # noqa: BLE001
            logger.error("Failed to generate self-signed cert: %s", e)
            use_ssl = False

    config_kwargs = {
        "app": "butler.core.api:app",
        "host": host,
        "port": port,
        "log_level": "info",
    }
    if use_ssl and ssl_cert and ssl_key:
        config_kwargs["ssl_certfile"] = str(ssl_cert)
        config_kwargs["ssl_keyfile"] = str(ssl_key)

    uvicorn.run(**config_kwargs)


def start_api_server_thread(
    host: str | None = None, port: int | None = None, use_ssl: bool | None = None
) -> threading.Thread:
    """Starts the REST API Server in a daemon background thread."""
    settings = load_gateway_settings()
    host = host or settings["host"]
    port = int(port or settings["port"])
    if use_ssl is None:
        use_ssl = bool(settings["use_ssl"])
    t = threading.Thread(target=run_api_server, args=(host, port, use_ssl), daemon=True)
    t.start()
    logger.info(
        "Secure REST API server thread launched on %s:%s (ssl=%s, e2e=%s)",
        host,
        port,
        use_ssl,
        settings["e2e_enabled"],
    )
    return t
