import logging
import os
import sys
import threading
from typing import Any

from butler.core.lifecycle import SystemLifecycle, LifecycleState
from butler.core.scheduler import BackgroundScheduler
from butler.core.db_migrations import run_all_migrations
from butler.package_runtime.loader import PackageLoader
from butler.memory import MemoryManager
from butler.agent.agent import Agent
from butler.core.db_migrations import run_all_migrations
from butler.core.lifecycle import LifecycleState, SystemLifecycle
from butler.core.scheduler import BackgroundScheduler
from butler.memory.manager import MemoryManager
from butler.package_runtime.loader import PackageLoader
from butler.security.audit import SecurityAuditor
from butler.workflow.engine import WorkflowEngine

logger = logging.getLogger(__name__)


class ButlerRuntime:
    """
    Butler v2.0 Alpha 的核心运行时协调器（Runtime Coordinator）。
    负责统一初始化数据库表迁移、技能包加载、长期/短期记忆加载、后台调度、并开启 REST API 网关。
    """

    def __init__(
        self, db_path: str = None, host: str = "0.0.0.0", port: int = 5001, use_ssl: bool = True
    ):
        self.lifecycle = SystemLifecycle()
        self.scheduler = BackgroundScheduler()
        self.host = host
        self.port = port
        self.use_ssl = use_ssl
        self.db_path = db_path

        self.loader: PackageLoader | None = None
        self.memory: MemoryManager | None = None
        self.agent: Agent | None = None
        self.workflow: WorkflowEngine | None = None
        self.auditor = SecurityAuditor()
        self.dream_engine = None

    def init(self):
        """
        加载核心运行组件：数据库表、加载技能包、加载记忆系统并启动生命周期。
        """
        self.lifecycle.set_state(LifecycleState.STARTING)

        # 1. 自动执行 SQLite 数据表升级迁移
        logger.info("正在执行数据库升级与表迁移自检...")
        run_all_migrations()

        # 2. 依次加载核心框架层
        self.loader = PackageLoader(db_path=self.db_path)
        self.memory = MemoryManager(db_path=self.db_path)
        self.agent = Agent(db_path=self.db_path)
        self.workflow = WorkflowEngine(loader=self.loader)

        # 3. 添加默认的诊断心跳调度服务
        self.scheduler.add_job("system_ping", 60, lambda: logger.info("系统定时心跳检查正常。"))

        # 4. 做梦引擎（记忆整合 + RSI 策略自改进），每 4 小时检查一次（内部 24h 冷却）
        try:
            from butler.core.dream_engine import DreamEngine

            self.dream_engine = DreamEngine(None)
            self.scheduler.add_job("dream", 4 * 3600, self._run_dream)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"做梦引擎初始化失败（不影响主服务）: {e}")

        # 5. 定时任务：每分钟检查一次到期计划（任务定义与运行记录都落在 SQLite）
        self.schedule_runner = None
        try:
            from butler.core.cron import get_runner

            self.schedule_runner = get_runner()
            self.scheduler.add_job("schedule_tick", 60, self._tick_schedules)

            # 真跑：到期与「立即执行」都走进 AgentRuntime（可用 agent.schedule_executor=event 退回）
            from butler.core.cron.agent_executor import install as install_agent_executor

            install_agent_executor(timeout_seconds=self.schedule_runner.timeout_seconds)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"定时任务调度器初始化失败（不影响主服务）: {e}")

        self.lifecycle.set_state(LifecycleState.RUNNING)
        logger.info("Butler 核心运行时已全部就位并处于激活（RUNNING）状态。")

    def start(self, run_api_server: bool = True):
        """
        启动后台工作流调度引擎，并常驻拉起 API 安全网关对外提供连接。
        """
        self.init()
        self.scheduler.start()
        self._catch_up_schedules()

        if run_api_server:
            self._start_api_server()

    def _tick_schedules(self):
        """调度线程内执行：到期就跑，异常只记日志，不打断其它后台任务。"""
        if self.schedule_runner is None:
            return
        try:
            fired = self.schedule_runner.tick()
            if fired:
                logger.info(f"[Schedule] 本轮执行 {len(fired)} 个定时任务")
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[Schedule] 调度轮询失败: {e}")

    def _catch_up_schedules(self):
        """应用刚恢复：错过的任务各补跑一次，周期任务不重放离线期间的每个周期。"""
        if self.schedule_runner is None:
            return
        try:
            fired = self.schedule_runner.startup_catch_up()
            if fired:
                logger.info(f"[Schedule] 启动补跑 {len(fired)} 个错过的任务")
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[Schedule] 启动补跑失败: {e}")

    def _run_dream(self):
        """定时做梦（调度线程内执行，异常不阻断服务）。"""
        try:
            if self.dream_engine is not None:
                self.dream_engine.dream()
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[Dream] 定时做梦失败: {e}")

    def stop(self):
        self.lifecycle.set_state(LifecycleState.STOPPING)
        self.scheduler.stop()
        self.lifecycle.set_state(LifecycleState.SHUTDOWN)
        logger.info("Butler 运行时已平稳退出。")

    def _start_api_server(self):
        """
        启动用于连接 2x2 UI 交互前端的 FastAPI API 高安全网关。
        """
        try:
            import uvicorn
            from fastapi import Depends, FastAPI, Header, HTTPException
        except ImportError:
            logger.warning("FastAPI 或 Uvicorn 未安装，正在尝试自动热安装依赖...")
            import subprocess

            subprocess.run([sys.executable, "-m", "pip", "install", "fastapi", "uvicorn"])
            import uvicorn
            from fastapi import Depends, FastAPI, Header, HTTPException

        app = FastAPI(title="Butler AI Employee OS API Gateway", version="2.0.0-Alpha")
        runtime_instance = self

        # API 鉴权令牌：从 SecretVault 或环境变量获取，禁止使用占位符
        API_TOKEN = os.getenv("BUTLER_API_TOKEN")
        if not API_TOKEN or API_TOKEN == "BUTLER_TOKEN_PLACEHOLDER":
            import secrets as _secrets

            API_TOKEN = _secrets.token_hex(32)
            # 让挂载的 butler.core.api 使用同一 token，避免两个网关鉴权不一致。
            os.environ.setdefault("BUTLER_API_TOKEN", API_TOKEN)
            logger.warning(
                "[Security] BUTLER_API_TOKEN 未配置，已自动生成临时 token。"
                "建议设置环境变量 BUTLER_API_TOKEN 或通过 SecretVault 持久化。"
            )

        def verify_token(authorization: str | None = Header(None)):
            if not authorization:
                raise HTTPException(
                    status_code=401, detail="请求未携带 Authorization 头（缺失 Token）"
                )
            token = authorization.split(" ")[-1]
            if token != API_TOKEN:
                raise HTTPException(status_code=403, detail="API Token 校验未通过，无权访问")
            return True

        @app.get("/api/health")
        def health_check():
            return {"status": runtime_instance.lifecycle.state, "version": "2.0.0-Alpha"}

        @app.post("/api/task")
        def create_task(payload: dict[str, Any], authenticated: bool = Depends(verify_token)):
            task_input = payload.get("task")
            if not task_input:
                raise HTTPException(status_code=400, detail="请求体中缺失必填的 'task' 字段。")

            task_id = f"task_{os.urandom(4).hex()}"
            runtime_instance.auditor.log_action_permission(
                "api-gateway", f"通过 API 创建任务: {task_input}", "approved"
            )

            # 开启后台线程非阻塞运行，防止 HTTP 请求堵塞
            def run():
                try:
                    runtime_instance.agent.run_task(task_input)
                except Exception as ex:
                    logger.error(f"异步执行 API 任务时抛出错误: {ex}")

            threading.Thread(target=run, daemon=True).start()

            return {"id": task_id, "status": "running"}

        @app.get("/api/packages")
        def list_packages(authenticated: bool = Depends(verify_token)):
            return runtime_instance.loader.registry.list_packages()

        @app.get("/api/tasks")
        def list_tasks(authenticated: bool = Depends(verify_token)):
            return runtime_instance.agent.list_tasks()

        # 应用层端到端加密（与 butler.core.api 共用 e2e_crypto）
        try:
            from butler.core.e2e_crypto import (
                E2EError,
                decrypt_payload,
                encrypt_payload,
                envelope_key_id,
            )

            @app.get("/api/e2e/info")
            def runtime_e2e_info(authenticated: bool = Depends(verify_token)):
                return {
                    "enabled": True,
                    "version": 1,
                    "alg": "AES-256-GCM",
                    "ttl_seconds": 300,
                    "key_id": envelope_key_id(API_TOKEN),
                }

            @app.post("/api/e2e/task")
            def runtime_e2e_task(
                envelope: dict[str, Any], authenticated: bool = Depends(verify_token)
            ):
                try:
                    payload = decrypt_payload(envelope, API_TOKEN, context="rest")
                except E2EError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                task_input = payload.get("task") if isinstance(payload, dict) else None
                if not task_input:
                    return encrypt_payload({"error": "缺少 task"}, API_TOKEN)
                task_id = f"task_{os.urandom(4).hex()}"

                def run():
                    try:
                        runtime_instance.agent.run_task(task_input)
                    except Exception as ex:  # noqa: BLE001
                        logger.error(f"异步执行 E2E API 任务时抛出错误: {ex}")

                threading.Thread(target=run, daemon=True).start()
                return encrypt_payload({"id": task_id, "status": "running"}, API_TOKEN)

            # 把 butler.core.api 的完整功能/加密端点挂到同一端口，
            # 同时保留 runtime 自己的 /api/task、/api/packages、/api/tasks。
            from butler.core.api import app as core_api_app

            app.mount("/", core_api_app)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"核心 API/E2E 端点挂载失败（不影响基础运行时 API）: {exc}")

        ssl_kwargs = {}
        if self.use_ssl:
            try:
                from butler.core.sec_utils.certs import generate_self_signed_cert

                cert, key = generate_self_signed_cert()
                ssl_kwargs = {"ssl_certfile": str(cert), "ssl_keyfile": str(key)}
            except Exception as e:  # noqa: BLE001
                logger.warning(f"API TLS 证书生成失败，将使用 HTTP: {e}")
        scheme = "https" if ssl_kwargs else "http"
        logger.info(
            f"正在启动 API Gateway 高性能网关，监听地址: {scheme}://{self.host}:{self.port}"
        )
        uvicorn.run(app, host=self.host, port=self.port, log_level="warning", **ssl_kwargs)
