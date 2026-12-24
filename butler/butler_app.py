# I like Mi Jingzi.
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

try:
    import tkinter as tk
except ImportError:
    tk = None  # headless 模式不需要 tkinter
from dotenv import load_dotenv

# Add project root and local lib to sys.path to support portable/local dependency installation
project_root = Path(__file__).resolve().parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

lib_path = project_root / "lib_external"
if lib_path.exists():
    import site

    site.addsitedir(str(lib_path))

from butler.core.environment import run_preflight_check

# Run environment check as early as possible
run_preflight_check()

import contextlib

from butler.CommandPanel import CommandPanel
from butler.core import legacy_commands  # noqa: F401 — 导入即注册旧版意图
from butler.core.asset_downloader import download_essential_assets
from butler.core.battery_manager import battery_manager
from butler.core.bootstrap import build_container, get_secure_runner_token
from butler.core.cron_scheduler import cron_scheduler
from butler.core.display_protocol import display_server
from butler.core.dream_engine import DreamEngine
from butler.core.event_bus import event_bus
from butler.core.extension_manager import extension_manager
from butler.core.focus_mode import FocusMode
from butler.core.habit_manager import habit_manager
from butler.core.hybrid_link import HybridLinkClient
from butler.core.intent_dispatcher import intent_registry
from butler.core.intents import *  # noqa: F401, F403 — 触发所有 @register_intent 装饰器注册
from butler.core.local_nlu import LocalNLU
from butler.core.memory.memory_engine import (
    LongMemoryItem,
    RedisLongMemory,
    SQLiteLongMemory,
    UnifiedMemoryEngine,
    ZvecLongMemory,
    hybrid_memory_manager,
)
from butler.core.message_bus import message_bus
from butler.core.nlu_service import NLUService
from butler.core.proactive_agent import ProactiveAgent
from butler.core.runner_server import RunnerServer
from butler.core.self_healing import SelfHealing
from butler.core.sensing_api import init_sensing_api
from butler.core.skill_manager import SkillManager
from butler.core.task_manager import task_manager
from butler.core.team_manager import TeamManager
from butler.core.voice_service import VoiceService
from butler.core.workflow_engine import WorkflowEngine
from butler.interpreter import interpreter
from butler.resource_manager import PerformanceMode, ResourceManager
from butler.usb_screen import USBScreen
from package.core_utils.config_loader import config_loader
from package.core_utils.log_manager import LogManager
from package.core_utils.quota_manager import quota_manager
from package.device.standalone_manager import StandaloneManager

logger = logging.getLogger(__name__)


class Butler:
    def __init__(self, root=None, usb_screen=None, headless=False):
        self.root = root
        self.usb_screen = usb_screen
        self.resource_manager = ResourceManager()
        self.display_mode = "host"
        self.running = True
        self.pending_dev_code = None

        self._check_environment()
        load_dotenv()
        self.logger = LogManager.get_logger(__name__)

        # ----------------------------------------------------
        # HAL peripheral connection auto-detection try-except
        # ----------------------------------------------------
        self.hardware_linked = False
        try:
            from package.device.stm32_hw_bridge import STM32HardwareBridge

            bridge = STM32HardwareBridge()
            node_port = bridge.find_node()
            if node_port:
                self.hardware_linked = True
                self.logger.info(f"[HAL] STM32 硬件外设已检测并关联在端口: {node_port}")
            else:
                self.logger.info("[HAL] 未检测到物理 STM32 硬件。")
        except Exception as e:
            self.logger.warning(f"[HAL] 硬件自动检测异常: {e}")

        if not self.hardware_linked:
            self.logger.info("\033[1;33m[HAL] 未检测到硬件外设，已自动进入纯软件管家模式。\033[0m")

        # Load configurations
        self.config = config_loader._config
        self.prompts = self._load_json_resource("prompts.json")
        self.program_mapping = self._load_json_resource("program_mapping.json")

        # Initialize long memory (required early for NLU)
        self._initialize_long_memory()

        # Pre-create services needed before container build
        self.nlu_service = NLUService(config_loader.get("api.deepseek.key"), self.prompts)
        self.voice_service = VoiceService(
            self.handle_user_command, self.ui_print, self._on_voice_status_change
        )
        self.skill_manager = SkillManager()
        self.skill_manager.load_skills()
        self.skill_manager.start_monitoring()
        self.local_nlu = LocalNLU(self.skill_manager)
        self.team_manager = TeamManager.get_instance(self)

        # Inject resource manager into battery manager for mode awareness
        battery_manager.res_mgr = self.resource_manager

        # Initialize KAIROS Suite
        self.dream_engine = DreamEngine(self)
        self.proactive_agent = ProactiveAgent(self)
        self.focus_mode = FocusMode(self)
        self.sensing_api = init_sensing_api(self)
        self.workflow_engine = WorkflowEngine(self)
        self.self_healing = SelfHealing(self)

        # Sense -> Decide -> Act pattern is implemented via _autonomous_agent_loop
        display_server.start()
        self._setup_kairos_tasks()

        # Apply voice config
        voice_mode = self.config.get("voice", {}).get("mode", "auto")
        self.voice_service.set_voice_mode(voice_mode)

        # 边说边点：把屏幕动作接到语音通道上。
        # 只念真正的操作（点击/输入/按键/拖拽），截屏与等待不念；
        # 播报异步、失败静默，绝不影响动作本身的成败。
        try:
            from butler.core.agent_runtime import screen_narrate

            if self.config.get("agent.narrate_screen_actions", True):
                screen_narrate.set_narrator(self.voice_service.speak)
        except Exception as e:
            logger.warning("接上屏幕播报失败: %s", e)

        # Initialize Hybrid Link for system utility
        self.sysutil = HybridLinkClient(
            executable_path=str(project_root / "programs/hybrid_sysutil/sysutil"),
            fallback_enabled=True,
        )
        self.sysutil.start()

        # Initialize Standalone Manager
        self.standalone_manager = StandaloneManager(self)
        self.standalone_manager.start()

        # Initialize Secret Vault (via bootstrap helper)
        from butler.core.bootstrap import _resolve_secret_vault

        self.secret_vault = _resolve_secret_vault()

        # Initialize Runner Server (security: token via bootstrap helper)
        runner_config = self.config.get("runner_server", {}) or {}
        runner_token = get_secure_runner_token(self.secret_vault)
        runner_use_ssl = os.environ.get("BUTLER_RUNNER_USE_SSL")
        runner_use_ssl = (
            runner_use_ssl.lower() in ("1", "true", "yes", "on")
            if runner_use_ssl is not None
            else bool(runner_config.get("use_ssl", True))
        )
        runner_e2e = os.environ.get("BUTLER_RUNNER_E2E")
        runner_e2e = (
            runner_e2e.lower() in ("1", "true", "yes", "on")
            if runner_e2e is not None
            else bool(runner_config.get("e2e_enabled", True))
        )
        self.runner_server = RunnerServer(
            host=os.environ.get("BUTLER_RUNNER_HOST") or runner_config.get("host", "127.0.0.1"),
            port=int(os.environ.get("BUTLER_RUNNER_PORT") or runner_config.get("port", 8000)),
            token=runner_token,
            use_ssl=runner_use_ssl,
            e2e_enabled=runner_e2e,
            max_message_mb=runner_config.get("max_message_mb", 2),
        )
        self.runner_server.register_event_callback(self._on_runner_event)
        self.runner_server.start()

        # Initialize REST API Secure Gateway (config.yaml -> api_gateway)
        from butler.core.api import start_api_server_thread

        gateway_config = self.config.get("api_gateway", {}) or {}
        api_host = os.environ.get("BUTLER_API_HOST") or gateway_config.get("host") or "127.0.0.1"
        api_port = int(os.environ.get("BUTLER_API_PORT") or gateway_config.get("port") or 5001)
        api_use_ssl = gateway_config.get("use_ssl", True)
        if os.environ.get("BUTLER_API_USE_SSL") is not None:
            api_use_ssl = os.environ["BUTLER_API_USE_SSL"].lower() in ("1", "true", "yes", "on")
        self.api_server_thread = start_api_server_thread(
            host=api_host,
            port=api_port,
            use_ssl=bool(api_use_ssl),
        )

        # Initialize Encryption Suite
        from package.security.encrypt import DualLayerEncryptor

        self.dual_encryptor = DualLayerEncryptor()

        # Inject self into interpreter for skill interception
        interpreter.butler_app = self

        # Build AppContainer (declarative dependency injection)
        self.container = build_container(self, config_loader, self.prompts)

        # Native agent runtime: LLM-driven tool-calling loop (agent.runtime=true by default).
        # Falls back to the legacy intent loop if construction fails.
        try:
            from butler.core.agent_runtime.butler_adapter import ButlerAgentBridge

            self.agent_bridge = ButlerAgentBridge(
                self,
                enabled=bool(self.config.get("agent", {}).get("runtime", True)),
                echo_assistant=False,
            )
            self.logger.info(f"[Agent] Native runtime enabled={self.agent_bridge.enabled}")
        except Exception as e:
            self.agent_bridge = None
            self.logger.warning(f"[Agent] Native runtime unavailable, using legacy loop: {e}")

        # 主动代理：按配置启动周期任务调度器（默认关闭，避免后台消耗额度）
        try:
            if self.config.get("agent", {}).get("scheduler_autostart", False):
                from butler.core.agent_scheduler import get_scheduler

                get_scheduler().start()
                self.logger.info("[Agent] 主动代理调度器已启动")
        except Exception as e:
            self.logger.warning(f"[Agent] 调度器启动失败: {e}")

        # Print Geek Startup Banner
        self._print_startup_banner(headless)

        self.ui_suggested = False
        self.waiting_for_ui_confirm = False
        self._interaction_count = 0

    def _print_startup_banner(self, headless):
        # 1. Determine Memory Backend
        try:
            fact_db_cls = type(self.long_memory.fact_db).__name__
            if "Redis" in fact_db_cls:
                memory_status = "Redis (Cloud Mode)"
            elif "Zvec" in fact_db_cls:
                memory_status = "Zvec (Local Mode)"
            else:
                memory_status = "SQLite (Local Mode)"
        except Exception:
            memory_status = "SQLite (Local Mode)"

        # 2. Determine Voice Mode
        try:
            v_mode = self.voice_service.mode
            _voice_labels = {
                "native": "系统原生",
                "local": "本地 Faster-Whisper",
                "baidu": "百度语音 API",
                "google": "Google Cloud",
                "azure": "Azure Speech",
                "text": "纯文本",
            }
            voice_status = _voice_labels.get(v_mode, f"模式: {v_mode}")
        except Exception:
            voice_status = "未知"

        # 3. Determine UI Mode
        if headless:
            ui_status = "Headless"
        elif self.root is not None:
            ui_status = "Classic Admin TUI/GUI"
        else:
            ui_status = "Modern Glassmorphism"

        # 4. Determine HAL Status
        hal_status = "Hardware-Linked" if self.hardware_linked else "Software-Only"

        banner = f"""\033[1;36m
  ██████╗ ██╗   ██╗████████╗██╗     ███████╗██████╗
  ██╔══██╗██║   ██║╚══██╔══╝██║     ██╔════╝██╔══██╗
  ██████╔╝██║   ██║   ██║   ██║     █████╗  ██████╔╝
  ██╔══██╗██║   ██║   ██║   ██║     ██╔══╝  ██╔══██╗
  ██████╔╝╚██████╔╝   ██║   ███████╗███████╗██║  ██║
  ╚══════╝  ╚═════╝    ╚═╝   ╚══════╝╚══════╝╚═╝  ╚═╝\033[1;32m v2.0.0\033[0m

  \033[1;32m[Memory]\033[0m Backend: \033[1;33m{memory_status}\033[0m
  \033[1;32m[Voice]\033[0m  Mode:    \033[1;33m{voice_status}\033[0m
  \033[1;32m[UI]\033[0m     Mode:    \033[1;33m{ui_status}\033[0m
  \033[1;32m[HAL]\033[0m    Status:  \033[1;33m{hal_status}\033[0m
"""
        # Startup Key configuration diagnostics
        api_key = config_loader.get("api.deepseek.key")
        if not api_key or "YOUR_" in str(api_key):
            banner += "\n  \033[1;31m[⚠️ 警告/Warning]\033[0m AI service unavailable. Reason: DEEPSEEK_API_KEY not configured.\n  Please set in .env:\n  DEEPSEEK_API_KEY=xxxxx\n"

        banner += "        "
        print(banner)

    def _get_runner_env_prompt_extension(self) -> str:
        """
        获取已连接 Go 执行节点的精简环境状态提示词。
        """
        try:
            if hasattr(self, "runner_server") and self.runner_server:
                runners_info = self.runner_server.get_all_runners_info()
                if runners_info:
                    ext = "\n### 🖥️ 活跃远程执行节点环境 (Active Go Runners Environment)\n"
                    ext += "当前已连接以下 Butler-Runner 执行节点。当执行涉及多端控制、设备命令或文件传输时，请严格根据对应节点的系统环境和可用工具链来规划方案，避免下发不兼容的指令：\n"
                    for r in runners_info:
                        rid = r.get("runner_id")
                        env = r.get("env_info", {})
                        if env:
                            tools = ", ".join(env.get("available_tools", [])) or "无"
                            admin_status = (
                                "管理员权限 (Admin/Root)" if env.get("is_admin") else "普通用户权限"
                            )
                            ext += (
                                f"- **节点名称 (Runner ID)**: `{rid}`\n"
                                f"  - 操作系统: `{env.get('os')}` / `{env.get('arch')}`\n"
                                f"  - 默认终端 (Shell): `{env.get('default_shell')}`\n"
                                f"  - 权限级别: `{admin_status}`\n"
                                f"  - 可用系统工具链 (Tools): `{tools}`\n"
                            )
                    return ext
        except Exception as e:
            self.logger.error(f"Error building runner env prompt: {e}")
        return ""

    def _load_json_resource(self, filename):
        path = Path(__file__).parent / filename
        try:
            with path.open("r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            self.logger.error(f"Failed to load {filename}: {e}")
            return {}

    def _initialize_long_memory(self):
        """初始化统一记忆引擎。"""
        api_key = config_loader.get("api.deepseek.key")
        backend = None

        # 1. 尝试 Redis
        try:
            if api_key:
                backend = RedisLongMemory(api_key=api_key)
                backend.init(self.logger)
        except Exception as e:
            self.logger.warning(f"无法初始化 RedisLongMemory: {e}")

        # 2. 尝试 Zvec
        if not backend:
            try:
                if api_key:
                    backend = ZvecLongMemory(api_key=api_key)
                    backend.init(self.logger)
            except Exception as e2:
                self.logger.error(f"无法初始化 ZvecLongMemory: {e2}")

        # 3. 降级到 SQLite
        if not backend:
            self.logger.info("降级到 SQLiteLongMemory...")
            backend = SQLiteLongMemory()
            backend.init(self.logger)

        # 封装为统一记忆引擎 (Unified Memory Engine)
        self.long_memory = UnifiedMemoryEngine(backend, hybrid_memory_manager)
        self.long_memory.init(self.logger)

    def _on_voice_status_change(self, is_listening):
        event_bus.emit("voice_status", is_listening)

    def _setup_kairos_tasks(self):
        """配置 KAIROS 自动化任务"""
        # 1. 记忆整合 (每 24 小时检查一次)
        cron_scheduler.add_task("dream", interval_seconds=3600 * 4, permanent=True)
        event_bus.subscribe("cron:dream", self.dream_engine.dream)

        # 2. 主动模式 Tick (每 1 小时检查一次)
        cron_scheduler.add_task("proactive-tick", interval_seconds=3600, permanent=True)
        event_bus.subscribe("cron:proactive-tick", self.proactive_agent.tick)

        # 3. 工作流监听 (支持新版 DAG 引擎)
        event_bus.subscribe("workflow_execute", self.workflow_engine.execute_workflow)

        # 4. 时光机心跳与清理：定期记录系统状态并清理过期快照
        cron_scheduler.add_task("timemachine_tick", interval_seconds=30, permanent=True)
        event_bus.subscribe("cron:timemachine_tick", self._record_system_snapshot)

        cron_scheduler.add_task("timemachine_cleanup", interval_seconds=86400, permanent=True)
        event_bus.subscribe("cron:timemachine_cleanup", lambda: self._timemachine_cleanup(7))

        # 5. 集群发现：启动局域网 Agent 扫描（没装 grpc 时跳过，不影响本地功能）
        try:
            from butler.core.cluster_manager import cluster_manager

            cluster_manager.start_discovery()
        except ImportError as exc:
            self.logger.warning("集群发现未启动（缺少可选依赖）：%s", exc)

        # 启动调度器
        cron_scheduler.start()

    def _on_runner_event(self, runner_id: str, data: dict[str, Any]):
        """Handles incoming messages from remote runners."""
        msg_type = data.get("status")
        if msg_type == "screenshot":
            event_bus.emit("screenshot_update", data.get("data"))
            self.ui_print(f"收到来自运行节点 '{runner_id}' 的屏幕截图。", tag="system_message")
        elif msg_type == "sys":
            self.ui_print(
                f"运行节点 '{runner_id}' 系统信息: {data.get('data')}", tag="system_message"
            )
        elif msg_type == "ok":
            self.ui_print(f"运行节点 '{runner_id}' 反馈: {data.get('data')}", tag="system_message")
        elif msg_type == "fail":
            self.ui_print(f"运行节点 '{runner_id}' 错误: {data.get('error')}", tag="error")

    def ui_print(self, message, tag="ai_response", response_id=None):
        # Log all UI output to structured log
        lvl = logging.ERROR if tag == "error" else logging.INFO
        self.logger.log(lvl, f"[UI:{tag}] {message}")

        # [TimeMachine] 记录 UI 输出事件
        try:
            from butler.core.time_machine import time_machine

            time_machine.record(
                "ui_event", {"message": message, "tag": tag, "response_id": response_id}
            )
        except Exception as exc:
            logger.debug("TimeMachine 记录 UI 事件失败: %s", exc)

        if tag == "ai_response_start":
            tag = "ai_response"

        # Internal emit helper to ensure UI operations happen in the main thread
        def do_emit():
            if self.display_mode in ("host", "both"):
                event_bus.emit("ui_output", message, tag, response_id)

            # Sync to hardware displays
            if self.display_mode in ("usb", "both"):
                if self.usb_screen:
                    self.usb_screen.display(message, clear_screen=True)
                display_server.push_update({"type": "text", "content": message, "tag": tag})

        if self.root:
            self.root.after(0, do_emit)
        else:
            do_emit()

    def speak(self, text):
        """朗读给定的文本并在 UI 中打印。同时利用统一引擎记录至事实数据库和日志系统。"""
        self.ui_print(text, tag="ai_response")

        # 使用统一引擎的一键存储功能实现数据共享
        self.long_memory.save_fact(text, metadata={"role": "assistant"})

        self.voice_service.speak(text)

    def handle_user_command(self, command, programs=None):
        if not command:
            return
        cmd = command.strip()

        # Notify proactive agent of activity
        self.proactive_agent.update_activity()

        # Quota Check (Global Halt)
        if quota_manager.halt_system and not quota_manager.check_quota():
            report = quota_manager.get_usage_report()
            msg = "⚠️ 系统已锁定: API 额度已耗尽。"
            self.ui_print(msg, tag="error")
            self.voice_service.speak("系统额度已耗尽，已停止所有操作。")
            return

        # 利用统一引擎记录用户交互（日志 + 事实同步）
        self.long_memory.logs.add_daily_log(f"User: {cmd}")

        # Easter Egg Detection
        if "tmd要是中考分不那么低一中就去了" in cmd or ("一中" in cmd and "早读" in cmd):
            self._trigger_no1_middle_school_easter_egg()
            return

        # Handle UI confirmation prompt
        if self.waiting_for_ui_confirm:
            if any(
                word in cmd.lower() for word in ["是", "好", "打开", "需要", "yes", "ok", "open"]
            ):
                self.waiting_for_ui_confirm = False
                self.ui_print("正在为您打开 UI 界面...")
                self._activate_full_ui()
                return
            elif any(word in cmd.lower() for word in ["不", "否", "取消", "no", "cancel"]):
                self.waiting_for_ui_confirm = False
                self.ui_print("已取消 UI 启动。")
                return

        # Command Dispatching
        if cmd.startswith("/voice-mode "):
            mode = cmd.split()[1].lower()
            if self.voice_service.set_voice_mode(mode):
                self.ui_print(f"语音模式切换到: {mode}")
            else:
                self.ui_print("无效模式", tag="error")
        elif cmd == "/cleanup":
            self.ui_print("正在执行系统数据回收...")
            try:
                from package import data_recycler

                summary = data_recycler.run()
                self.ui_print(summary)
            except Exception as e:
                self.ui_print(f"数据回收失败: {e}", tag="error")
        elif cmd.startswith("/theme "):
            parts = cmd.split()
            if len(parts) > 1:
                theme = parts[1].lower()
                if theme in ["dark", "light", "google", "apple"]:
                    if theme == "dark":
                        theme = "apple"
                    if theme == "light":
                        theme = "google"
                    config_loader.set("display.theme", theme)
                    self.ui_print(f"主题切换到: {theme}")
                    event_bus.emit("theme_change", theme)
                else:
                    self.ui_print("无效主题", tag="error")
        elif cmd.startswith("/encrypt ") or cmd.startswith("/decrypt "):
            parts = cmd.split()
            if len(parts) > 1:
                path = parts[1]
                mode = "encrypt" if cmd.startswith("/encrypt") else "decrypt"
                self._handle_advanced_encryption(path, mode)
        elif cmd.startswith("/legacy "):
            self._handle_legacy_command(cmd[8:])
        elif cmd == "/skills":
            report = ["🛠️ **Butler 技能列表:**\n"]
            manifests = self.skill_manager.manifests
            if not manifests:
                report.append("当前无已加载的技能。")
            else:
                for s_id, meta in manifests.items():
                    name = meta.get("name", s_id)
                    desc = meta.get("description", "无描述")
                    fmt = meta.get("format", "unknown")
                    risk = meta.get("risk", "low")
                    is_core = " [核心]" if meta.get("is_core") else ""
                    has_python = "🐍" if meta.get("has_python") else ""
                    has_binary = "⚙️" if meta.get("has_binary") else ""
                    has_frontend = "🖥️" if meta.get("has_frontend") else ""
                    report.append(
                        f"- **{s_id}**{is_core} ({fmt})\n"
                        f"  名称: {name}\n"
                        f"  描述: {desc}\n"
                        f"  风险等级: {risk}\n"
                        f"  类型: {has_python}{has_binary}{has_frontend} {meta.get('type', '未分类')}"
                    )
            self.ui_print("\n".join(report), tag="system_message")
        elif cmd.startswith("/use-skill ") or cmd.startswith("/skill "):
            parts = cmd.split(maxsplit=2)
            if len(parts) < 2:
                self.ui_print(
                    "用法: /skill <技能ID> [action]\n可用技能列表请使用 /skills", tag="error"
                )
                return
            skill_id = parts[1]
            action = parts[2] if len(parts) > 2 else "run"

            if skill_id not in self.skill_manager.manifests:
                self.ui_print(
                    f"❌ 技能 '{skill_id}' 未找到。使用 /skills 查看所有可用技能。", tag="error"
                )
                return

            self.ui_print(
                f"🔧 正在手动调用技能: {skill_id} (action={action})...", tag="system_message"
            )
            manifest = self.skill_manager.manifests[skill_id]
            entities = {"action": action}

            skill_contents = self.skill_manager.get_skill_instruction(skill_id)
            if skill_contents:
                self.ui_print(f"📋 技能指令:\n{skill_contents[:500]}...", tag="system_message")

            result = self.skill_manager.execute(
                skill_id, action, entities=entities, butler_app=self
            )

            if isinstance(result, dict) and result.get("status") == "pending_confirmation":
                self.speak(result.get("message", "需要确认"))
            elif result:
                self.ui_print(f"✅ 技能执行结果:\n{str(result)[:1000]}", tag="ai_response")
                self.speak(str(result)[:200])
            else:
                self.ui_print("⚠️ 技能未返回有效结果。", tag="error")
        elif cmd.startswith("/skill-info "):
            skill_id = cmd.split(maxsplit=1)[1] if " " in cmd else ""
            if not skill_id:
                self.ui_print("用法: /skill-info <技能ID>", tag="error")
                return

            manifest = self.skill_manager.manifests.get(skill_id)
            if not manifest:
                self.ui_print(f"❌ 技能 '{skill_id}' 未找到。", tag="error")
                return

            contents = self.skill_manager.get_skill_instruction(skill_id)
            config = self.skill_manager.configs.get(skill_id, {})

            info = [
                f"📖 **技能详情: {skill_id}**\n",
                f"- 名称: {manifest.get('name', skill_id)}",
                f"- 格式: {manifest.get('format', 'unknown')}",
                f"- 描述: {manifest.get('description', '无描述')}",
                f"- 版本: {manifest.get('version', 'N/A')}",
                f"- 作者: {manifest.get('author', 'N/A')}",
                f"- 风险等级: {manifest.get('risk', 'low')}",
                f"- 核心插件: {'是' if manifest.get('is_core') else '否'}",
                f"- Python: {'✅' if manifest.get('has_python') else '❌'}",
                f"- 二进制: {'✅' if manifest.get('has_binary') else '❌'}",
                f"- 前端: {'✅' if manifest.get('has_frontend') else '❌'}",
                f"- 路径: {manifest.get('path', 'N/A')}",
            ]

            provides = manifest.get("provides", [])
            if provides:
                info.append(f"- 提供: {', '.join(provides)}")

            requires = manifest.get("requires", {})
            if requires:
                info.append(f"- 依赖: {json.dumps(requires, ensure_ascii=False)}")

            keywords = manifest.get("keywords", [])
            if keywords:
                info.append(f"- 关键词: {', '.join(keywords)}")

            if actions := manifest.get("actions", []):
                info.append(f"- 可用动作: {', '.join(actions)}")

            if contents:
                info.append(f"\n📋 **SKILL.md 指令摘要:**\n{contents[:300]}")

            if config:
                config_str = json.dumps(config, ensure_ascii=False, indent=2)
                info.append(f"\n⚙️ **配置:**\n```\n{config_str[:500]}\n```")

            self.ui_print("\n".join(info), tag="system_message")
        elif cmd.startswith("/py ") or cmd.startswith("/python "):
            code = cmd.split(maxsplit=1)[1]
            self._execute_with_interpreter("python", code)
        elif cmd.startswith("/sh ") or cmd.startswith("/shell "):
            command = cmd.split(maxsplit=1)[1]
            self._execute_with_interpreter("shell", command)
        elif cmd == "/profile":
            self.ui_print(habit_manager.get_profile_summary(), tag="system_message")
        elif cmd == "/profile-reset":
            habit_manager.reset_profile()
            self.ui_print("用户画像与习惯已重置。", tag="system_message")
        elif cmd == "/kairos":
            percent, plugged = battery_manager.get_status()
            mode = self.resource_manager.get_mode().value
            status = (
                f"🌟 Butler KAIROS 状态:\n"
                f"- 性能模式: {mode}\n"
                f"- 电池电量: {percent}% ({'已插电' if plugged else '电池供电'})\n"
                f"- 节流状态: {'节流中' if battery_manager.should_throttle() else '全速'}\n"
                f"- 响应倍数: {battery_manager.get_sleep_multiplier()}x\n"
                f"- 协作队友: {len([m for m in self.team_manager.members if m['status'] != 'shutdown'])} 个活跃\n"
                f"- 自动做梦: 已就绪"
            )
            self.ui_print(status, tag="system_message")
        elif cmd.startswith("/performance "):
            mode_str = cmd.split()[1].lower()
            if mode_str == "high":
                self.resource_manager.set_mode(PerformanceMode.HIGH_PERFORMANCE)
                self.ui_print("性能模式已切换至: 高性能 (HIGH_PERFORMANCE)")
            elif mode_str == "eco":
                self.resource_manager.set_mode(PerformanceMode.ECO)
                self.ui_print("性能模式已切换至: 低功耗 (ECO)")
            elif mode_str == "normal":
                self.resource_manager.set_mode(PerformanceMode.NORMAL)
                self.ui_print("性能模式已切换至: 标准 (NORMAL)")
            else:
                self.ui_print("无效模式。可选: high, eco, normal", tag="error")
        elif cmd == "/dream":
            self.ui_print("正在手动启动做梦引擎...", tag="system_message")
            threading.Thread(target=self.dream_engine.dream, daemon=True).start()
        elif cmd.startswith("/focus"):
            parts = cmd.split()
            duration = int(parts[1]) if len(parts) > 1 else 25
            msg = self.focus_mode.start(duration)
            self.ui_print(msg, tag="system_message")
        elif cmd == "/focus-stop":
            msg = self.focus_mode.stop()
            self.ui_print(msg, tag="system_message")
        elif cmd == "/tasks":
            tasks = task_manager.list_business_tasks()
            report = "📋 **持久化任务看板**:\n"
            if not tasks:
                report += "当前无任务。"
            for t in tasks:
                m = {"pending": "[ ]", "in_progress": "[>]", "completed": "[x]"}.get(
                    t["status"], "[?]"
                )
                owner = f" @{t['owner']}" if t.get("owner") else ""
                report += f"{m} #{t['id']}: {t['subject']}{owner}\n"
            self.ui_print(report, tag="system_message")
        elif cmd == "/team":
            self.ui_print(self.team_manager.list_teammates(), tag="system_message")
        elif cmd == "/approve" and self.pending_dev_code:
            code = self.pending_dev_code
            self.pending_dev_code = None
            self.ui_print("已获得授权，正在执行代码...", tag="system_message")
            success, output = interpreter.run("python", code)
            self.ui_print(
                json.dumps(
                    {"type": "code_block", "language": "python", "code": code, "output": output}
                ),
                tag="code_block",
            )
        elif (
            cmd.startswith("记住这一点：")
            or cmd.startswith("记住：")
            or cmd.startswith("Remember this:")
        ):
            self._handle_manual_habit_learning(cmd)
        else:
            # 0. 动词识别 + 话题跟踪：高置信度本地精确执行（同义词归一）
            try:
                from butler.core.topic_manager import topic_manager
                from butler.core.verb_engine import verb_engine

                topic_event = topic_manager.observe(cmd)
                if topic_event.get("event") == "switch" and topic_event.get("message"):
                    self.ui_print(topic_event["message"], tag="system_message")

                segments = verb_engine.split_segments(cmd)
                matches = verb_engine.parse(cmd)
                # 复合句必须全部子句都高置信度命中才本地执行，否则交 AI 兑底
                if (
                    matches
                    and len(matches) == len(segments)
                    and all(not m.need_confirm for m in matches)
                ):
                    for m in matches:
                        entities = dict(m.slots)
                        entities["confirmed"] = bool(re.search(r"确认|确定", cmd))
                        self.ui_print(
                            f"本地动词命中: {m.intent_id} (置信度 {m.confidence:.2f})",
                            tag="system_message",
                        )
                        result = intent_registry.dispatch(
                            m.intent_id,
                            butler_app=self,
                            entities=entities,
                            programs=extension_manager.packages,
                        )
                        if result:
                            self.speak(str(result))
                    return
            except Exception as e:
                logging.getLogger(__name__).debug(f"动词识别快通道失败，转交常规流程: {e}")

            # Check if any LLM provider is configured (DeepSeek / OpenAI / Ollama / ...)
            try:
                from butler.core.llm_providers import resolve_llm_config

                ai_available = resolve_llm_config(config_loader.get).is_usable
            except Exception:
                api_key = config_loader.get("api.deepseek.key")
                ai_available = api_key and "YOUR_" not in str(api_key)

            if not ai_available:
                # 1. AI is not available: Attempt Local (AI-free) dispatch
                intent_id, entities, match_type = self.local_nlu.extract_intent(cmd)

                if match_type == "intent":
                    self.ui_print(f"本地命中意图: {intent_id}", tag="system_message")
                    handler_args = {
                        "butler_app": self,
                        "entities": entities,
                        "programs": extension_manager.packages,
                    }
                    result = intent_registry.dispatch(intent_id, **handler_args)
                    if result:
                        self.speak(str(result))
                    return
                elif match_type == "skill":
                    self.ui_print(f"本地命中技能: {intent_id}", tag="system_message")
                    result = self.skill_manager.execute(
                        intent_id,
                        entities.get("operation") or "run",
                        entities=entities,
                        butler_app=self,
                    )
                    if result:
                        self.speak(str(result))
                    return

            # 2. AI is available OR local fallback failed: Use Autonomous Agent Loop (Normal)
            threading.Thread(target=self._autonomous_agent_loop, args=(cmd,), daemon=True).start()

        self._interaction_count += 1
        if self._interaction_count % 3 == 0 or self._should_use_interpreter(cmd):
            threading.Thread(target=self._reflect_on_interaction, daemon=True).start()

    def _should_use_interpreter(self, command):
        keywords = ["文件", "计算", "报销", "总结", "文件夹", "excel", "word", "pdf", "分析"]
        return any(k in command.lower() for k in keywords)

    def _execute_with_interpreter(self, lang, code):
        self.ui_print(f"Executing {lang} code...", tag="system_message")
        success, output = interpreter.run(lang, code)
        self.ui_print(
            json.dumps({"type": "code_block", "language": lang, "code": code, "output": output}),
            tag="code_block",
        )

    def _execute_with_llm_interpreter(self, command):
        """Uses LLM to generate and run code (Open Interpreter style)."""
        self.ui_print("AI 正在思考并编写代码以开发解决方案...", tag="system_message")
        system_prompt = self.prompts.get("interpreter_system_prompt", {}).get("prompt")
        if not system_prompt:
            system_prompt = (
                "You are a desktop agent that solves tasks by writing Python code. "
                "ALWAYS output code in a block starting with ```python. "
                "If the task is complete, end your message with '任务已完成'。"
            )
        dev_instruction = (
            "\n\n**开发与持久化指南**:\n"
            "1. **按需开发**: 如果用户请求的是一个通用的功能，请将代码保存到 `package/custom_tools/` 目录下。\n"
            "2. **导入与注册**: 确保代码包含一个 `run(**kwargs)` 入口函数。\n"
            "3. **反馈进度**: 在编写和运行代码的过程中，清晰地告知用户你正在进行的操作。"
        )
        system_prompt += dev_instruction
        # Inject Go-runner active environments dynamically
        system_prompt += self._get_runner_env_prompt_extension()

        history = self.long_memory.get_recent_history(10)
        max_iterations = 5
        current_input = command

        for i in range(max_iterations):
            prompt = f"{system_prompt}\n\nUser Question: {current_input}"
            response = self.nlu_service.ask_llm(prompt, history)
            code_match = re.search(r"```python\n(.*?)```", response, re.DOTALL)
            if code_match:
                code = code_match.group(1)
                self.ui_print(
                    f"AI 已生成代码 (第 {i + 1} 步)。为了安全，请检查并在下方输入 `/approve` 以执行:",
                    tag="system_message",
                )
                self.ui_print(
                    json.dumps(
                        {
                            "type": "code_block",
                            "language": "python",
                            "code": code,
                            "output": "Waiting for /approve...",
                        }
                    ),
                    tag="code_block",
                )
                self.pending_dev_code = code
                break
            else:
                self.ui_print(response)
                break

    def _handle_legacy_command(self, legacy_command):
        """以旧版模式处理命令。"""
        self.ui_print(f"正在处理: {legacy_command}")
        skill_id = self.skill_manager.match_skill(legacy_command)
        if skill_id:
            nlu_result = self.nlu_service.extract_intent(
                legacy_command, self.long_memory.get_recent_history(10)
            )
            entities = nlu_result.get("entities", {})
            result = self.skill_manager.execute(
                skill_id, entities.get("operation"), entities=entities, butler_app=self
            )
            if isinstance(result, dict) and result.get("status") == "pending_confirmation":
                self.speak(result["message"])
            else:
                self.speak(str(result))
            return

        matched_intent = intent_registry.match_intent_locally(legacy_command)
        if not matched_intent:
            nlu_result = self.nlu_service.extract_intent(
                legacy_command, self.long_memory.get_recent_history(10)
            )
            matched_intent = nlu_result.get("intent", "unknown")
            entities = nlu_result.get("entities", {})
        else:
            entities = {}

        handler_args = {
            "butler_app": self,
            "entities": entities,
            "programs": extension_manager.packages,
        }
        if matched_intent in intent_registry._intents:
            result = intent_registry.dispatch(matched_intent, **handler_args)
            if result is not None:
                if isinstance(result, str):
                    self.speak(result)
                return
        try:
            ext_result = extension_manager.execute(
                matched_intent, command=legacy_command, args=entities
            )
            if ext_result is not None:
                self.speak(str(ext_result))
            return
        except ValueError:
            # 扩展管理器用 ValueError 表示「这条不是我的意图」，属于正常分派流程
            pass
        self._execute_with_llm_interpreter(legacy_command)

    def panel_command_handler(self, command_type, payload):
        threading.Thread(
            target=self._dispatch_command, args=(command_type, payload), daemon=True
        ).start()

    def _dispatch_command(self, command_type, payload):
        if command_type == "text":
            self.handle_user_command(payload)
        elif command_type == "execute_program":
            extension_manager.execute(payload)
        elif command_type == "display_mode_change":
            self.display_mode = payload
        elif command_type == "archive_action":
            self._handle_archive_action(payload)
        elif command_type == "manual_action":
            self._handle_manual_action(payload)
        elif command_type == "voice":
            if self.voice_service.is_listening:
                self.voice_service.stop_listening()
            else:
                self.voice_service.start_listening()

    def _handle_archive_action(self, payload):
        action = payload.get("action")
        if action == "preview":
            # 预览直接走 archive_manager（不解压、不启动外部程序），不依赖插件注册
            from butler.core.system import archive_manager

            zip_path = payload.get("zip_path")
            file_in_zip = payload.get("file_in_zip")
            res = archive_manager.handle_request(
                "preview_file",
                archive_path=zip_path,
                file_in_zip=file_in_zip,
                password=payload.get("password"),
                max_bytes=payload.get("max_bytes"),
            )
            event_bus.emit("archive_preview_update", zip_path, file_in_zip, res)
            return
        plugin = extension_manager.get_plugin("ArchiveManager")
        if not plugin:
            return
        if action == "open":
            zip_path, file_in_zip = payload.get("zip_path"), payload.get("file_in_zip")
            result = plugin.run("open_zip_file", {"zip_path": zip_path, "file_in_zip": file_in_zip})
            if result.success:
                extracted_path = result.result.get("extracted_path")

                def monitor_loop():
                    while True:
                        time.sleep(2)
                        res = plugin.run("detect_changes", {"extracted_path": extracted_path})
                        if res.result is True:
                            plugin.run(
                                "sync_zip_file", {"extracted_path": extracted_path, "action": "Y"}
                            )
                            break
                        if not os.path.exists(extracted_path):
                            break

                threading.Thread(target=monitor_loop, daemon=True).start()
        elif action == "list":
            result = plugin.run("list_zip_contents", {"zip_path": payload.get("zip_path")})
            if result.success:
                event_bus.emit("archive_browser_update", payload.get("zip_path"), result.result)

    def _handle_manual_action(self, payload):
        action = payload.get("action")
        try:
            import pyautogui

            if action == "screenshot":
                from package.device import os_utils

                event_bus.emit("screenshot_update", os_utils.capture_screen())
            elif action == "left_click":
                coord = payload.get("coordinate")
                if coord:
                    pyautogui.click(coord[0], coord[1])
                else:
                    pyautogui.click()
            elif action == "type" and payload.get("text"):
                pyautogui.write(payload.get("text"))
        except Exception as e:
            self.logger.error(f"Manual action error: {e}")

    def _reflect_on_interaction(self):
        try:
            history = self.long_memory.get_recent_history(4)
            reflection_prompt = (
                "你是一个观察敏锐且追求默契的助手。请深度分析以下对话，提取用户的'隐形习惯'与'协作默契点'。\n"
                "特别关注以下细节：\n"
                "1. **快捷需求**: 用户是否有特定的缩写、口头禅或模糊指令？\n"
                "2. **工具偏好**: 用户是否在处理某类任务时总是倾向于某个特定工具或参数？\n"
                "3. **雷区与痛点**: 用户曾纠正过你什么？用户不喜欢什么样的反馈？\n"
                "4. **工作流**: 用户的任务通常包含哪些固定的前后置步骤？\n\n"
                "请返回一个 JSON 格式的对象，包含以下可选键：\n"
                "- `preferences`: 字典。记录明确偏好和默契点。\n"
                "- `interaction_style`: 字符串。用户的沟通风格及情感偏好。\n"
                "- `common_tasks`: 列表。用户的高频任务描述。\n"
                "- `preferred_tools`: 列表。用户偏好的工具名。\n\n"
                "只返回 JSON，确保简洁精准。如果没有新发现，请返回空对象 {}。"
            )
            response = self.nlu_service.ask_llm(reflection_prompt, history, use_habit=False)
            json_match = re.search(r"(\{.*\})", response, re.DOTALL)
            if json_match:
                insights = json.loads(json_match.group(1))
                if insights:
                    habit_manager.update_from_reflection(insights)
        except Exception as e:
            self.logger.error(f"Reflection failed: {e}")

    def _record_system_snapshot(self):
        """定期记录系统资源与运行状态快照，并向 UI 广播实时热力图指标。"""
        try:
            from butler.core.algorithms import dras_manager
            from butler.core.time_machine import time_machine

            stats = dras_manager.get_system_stats()

            # Broadcast metrics to UI for heatmap via RunnerServer (WebSocket)
            if hasattr(self, "runner_server"):
                self.runner_server.broadcast_metrics(stats)

            snapshot = {
                "system": stats,
                "active_tasks": len(task_manager.volatile_tasks),
                "workflows": self.workflow_engine.list_workflows(),
            }
            time_machine.record("system_snapshot", snapshot)
        except Exception as e:
            self.logger.error(f"Failed to record system snapshot: {e}")

    def _timemachine_cleanup(self, days: int):
        """清理过期的时光机快照。"""
        try:
            from butler.core.time_machine import time_machine

            time_machine.cleanup(days)
            self.logger.info(f"TimeMachine cleanup complete (Retention: {days} days)")
        except Exception as e:
            self.logger.error(f"TimeMachine cleanup failed: {e}")

    def _trigger_no1_middle_school_easter_egg(self):
        """Triggers the 'No. 1 Middle School' nostalgia easter egg."""
        response = "那年的风很大，如果分数再高一点，也许真的能在一中的操场上开始早读。虽然 Butler 没法带你回到过去，但会陪你走向更好的未来。🌅"
        self.ui_print(response, tag="system_message")
        event_bus.emit("nostalgia_mode_activated")
        self.speak(response)
        try:
            item = LongMemoryItem.new(
                content=response,
                id=f"easter_egg_{time.time()}",
                metadata={"type": "easter_egg", "key": "no1_middle_school"},
            )
            self.long_memory.save([item])
        except Exception as exc:
            logger.debug("复活节彩蛋写入长期记忆失败: %s", exc)

    def _handle_manual_habit_learning(self, command: str):
        content = command.split("：", 1)[-1].split(":", 1)[-1].strip()
        if "核心码" in content:
            digits = re.findall(r"\d{6}", content)
            if digits:
                from package.security.encrypt import SecureVault

                if SecureVault.set_core_code(digits[0]):
                    self.ui_print("安全核心码已加载至加密内存。", tag="system_message")
                    return
        self.ui_print(f"正在将 '{content}' 存入核心记忆...", tag="system_message")
        try:
            response = self.nlu_service.ask_llm(
                f"Convert to habit JSON: {content}", [], use_habit=False
            )
            json_match = re.search(r"(\{.*\})", response, re.DOTALL)
            if json_match:
                habit_manager.update_from_reflection(json.loads(json_match.group(1)))
                self.ui_print("核心记忆已更新。", tag="system_message")
            else:
                habit_manager.update_preference("custom_note", content)
                self.ui_print("已作为自定义备注存入画像。", tag="system_message")
        except Exception as e:
            self.logger.error(f"Manual learning failed: {e}")

    def _handle_exit(self):
        """优雅关闭：先停服务，再停硬件，最后退出 UI。"""
        self.speak("再见")
        self.running = False

        # 1. 停止语音监听
        with contextlib.suppress(Exception):
            self.voice_service.stop_listening()

        # 2. 通过容器关闭所有服务（逆序依赖释放）
        if hasattr(self, "container"):
            try:
                self.container.shutdown_all()
            except Exception as e:
                self.logger.warning(f"容器关闭异常: {e}")

        # 3. 停止技能监控
        with contextlib.suppress(Exception):
            self.skill_manager.stop_monitoring()

        # 4. 停止 HybridLink
        with contextlib.suppress(Exception):
            self.sysutil.stop()

        # 5. 停止 Runner Server
        with contextlib.suppress(Exception):
            self.runner_server.stop()

        # 6. 退出 UI
        if self.root:
            self.root.quit()
        self.logger.info("系统已优雅关闭")

    def main(self):
        # Auto-download missing assets on startup
        download_essential_assets()

        self._cleanup_temp_files()
        self.voice_service.start_listening()
        try:
            from package.core_utils.autonomous_switch import AutonomousSwitch

            AutonomousSwitch().start(background=True)
        except Exception as exc:
            logger.warning("AutonomousSwitch 后台启动失败，自动切换能力不可用: %s", exc)
        self.speak("Butler 已启动并就绪")
        threading.Thread(target=self._update_ui_loop, daemon=True).start()

    def suggest_ui_activation(self):
        if not self.ui_suggested and self.display_mode in ("usb", "host") and self.root is None:
            self.speak("检测到可用屏幕。是否需要开启图形界面程序？")
            self.waiting_for_ui_confirm = True
            self.ui_suggested = True

    def _activate_full_ui(self):
        if self.root:
            return

        def launch():
            try:
                self.speak(
                    "提示：在当前终端环境下直接启动 Tkinter 可能需要有效的 X11/Wayland 转发。"
                )
                self.display_mode = "host"
            except Exception as exc:
                logger.debug("launch 阶段输出骨架屏提示失败: %s", exc)

        threading.Thread(target=launch, daemon=True).start()

    def _update_ui_loop(self):
        while self.running:
            try:
                if self.standalone_manager:
                    status = self.standalone_manager.get_status()
                    event_bus.emit(
                        "link_status",
                        status["connection"] == "Connected",
                        status["devices"][0] if status["devices"] else "",
                    )
            except Exception as exc:
                logger.debug("链路状态轮询失败，跳过本轮事件推送: %s", exc)

            # KAIROS Nap: 根据电池状态动态调整 UI 刷新频率
            nap_time = 5 * battery_manager.get_sleep_multiplier()
            time.sleep(nap_time)

    def _handle_advanced_encryption(self, path, mode):
        from package.security.encrypt import SecureVault

        code = SecureVault.get_core_code()
        if not code:
            self.ui_print("请先设置 6 位核心码。", tag="error")
            return
        try:
            out = (
                self.dual_encryptor.encrypt_file(path, code)
                if mode == "encrypt"
                else self.dual_encryptor.decrypt_file(path, code)
            )
            self.ui_print(f"成功: {out}")
        except Exception as e:
            self.ui_print(f"失败: {e}", tag="error")

    def _check_environment(self):
        """首次运行的环境自检。

        旧实现会在这里同步跑 `pip install -r requirements.txt`：没提示、没超时，
        离线时直接把启动流程挂住（界面一直是黑的）。现在改成：
        默认只做"关键依赖是否能导入"的快速检查并给出提示，绝不擅自联网安装；
        想让它自动装，显式设置 BUTLER_AUTO_INSTALL=1，且放到后台线程执行。
        """
        if (project_root / ".env_ready").exists():
            return

        auto = os.getenv("BUTLER_AUTO_INSTALL", "").strip().lower() in ("1", "true", "yes")
        if not auto:
            try:
                from package.core_utils import dependency_manager

                ok, missing = dependency_manager.verify_integrity()
                if not ok:
                    self._env_hint = (
                        "首次运行：缺少系统文件 "
                        + ", ".join(missing[:3])
                        + "，请运行 `butler doctor`"
                    )
            except Exception as exc:
                logger.debug("依赖完整性检查失败，跳过环境提示: %s", exc)
            return

        def _install_in_background():
            try:
                from package.core_utils import dependency_manager

                if "成功" in dependency_manager.run(command="install_all"):
                    (project_root / ".env_ready").touch()
            except Exception as exc:
                logger.warning("后台安装依赖失败，未写入 .env_ready: %s", exc)

        threading.Thread(target=_install_in_background, name="butler-deps", daemon=True).start()

    def _cleanup_temp_files(self):
        temp_dir = tempfile.gettempdir()
        for f in os.listdir(temp_dir):
            if f.startswith("butler_temp_"):
                try:
                    path = os.path.join(temp_dir, f)
                    if os.path.isfile(path):
                        os.remove(path)
                    else:
                        shutil.rmtree(path)
                except Exception as exc:
                    logger.debug("清理 butler_temp_ 临时文件失败: %s", exc)
        try:
            from package import data_recycler

            data_recycler.run()
        except Exception as exc:
            logger.warning("data_recycler 运行失败，本轮回收未执行: %s", exc)

    def _autonomous_agent_loop(self, command: str):
        """Autonomous agent loop with tool use and persistence."""
        # Preferred path: LLM native tool calling via AgentRuntime (tools + skills).
        bridge = getattr(self, "agent_bridge", None)
        if bridge is not None and bridge.enabled:
            try:
                result = bridge.run(command)
                response = (result.get("response") or "").strip()
                if response:
                    self.speak(response)
                elif result.get("stop_reason") == "error":
                    self.ui_print("⚠️ 模型调用失败，请检查 API Key / 网络后重试。", tag="error")
                    return
                else:
                    self.ui_print("任务已结束，但没有产出文本结论。", tag="system_message")
                self.logger.info(
                    f"[Agent] stop_reason={result.get('stop_reason')} turns={result.get('turns')}"
                )
                return
            except Exception as e:
                self.logger.error(
                    f"[Agent] Native runtime failed, falling back to legacy loop: {e}",
                    exc_info=True,
                )
                self.ui_print(f"⚠️ 新版 Agent 运行时出错，已回退旧流程: {e}", tag="error")

        history = self.long_memory.get_recent_history(10)
        messages = []

        # [Stage 2] 注入全局技能目录
        skill_extension = self.skill_manager.get_system_prompt_extension()
        if skill_extension:
            messages.append({"role": "system", "content": skill_extension})

        # 注入核心能力名单（内置功能，与技能各司其职）
        try:
            from butler.core.capabilities import capability_registry

            capability_section = capability_registry.prompt_section()
            if capability_section:
                messages.append({"role": "system", "content": capability_section})
        except Exception as exc:
            logger.warning("注入核心能力名单失败，模型将缺少能力目录: %s", exc)

        # Inject Go-runner active environments dynamically
        runner_env_extension = self._get_runner_env_prompt_extension()
        if runner_env_extension:
            messages.append({"role": "system", "content": runner_env_extension})

        for h in history:
            role = h.metadata.get("role", "user") if hasattr(h, "metadata") else "user"
            content = h.content if hasattr(h, "content") else str(h)
            messages.append({"role": role, "content": content})

        messages.append({"role": "user", "content": command})

        max_turns = 10
        for turn in range(max_turns):
            # 1. Check Inbox
            inbox = message_bus.read_inbox("lead")
            if inbox:
                messages.append(
                    {
                        "role": "user",
                        "content": f"<inbox>{json.dumps(inbox, ensure_ascii=False)}</inbox>",
                    }
                )

            # 2. Token Check & Compression
            if self.nlu_service.estimate_tokens(messages) > 3000:
                messages = self.nlu_service.compress_history(messages)

            # 3. Skill Activation (Stage 2: Instruction Injection)
            current_user_msg = next(
                (m["content"] for m in reversed(messages) if m["role"] == "user"), ""
            )
            matched_skill_id = self.skill_manager.match_skill(current_user_msg)
            if matched_skill_id:
                instruction = self.skill_manager.get_skill_instruction(matched_skill_id)
                if instruction:
                    verbose = os.getenv("BUTLER_VERBOSE_SKILLS", "false").lower() == "true"
                    if verbose:
                        self.ui_print(
                            f"💉 [Stage 2] 激活技能: {matched_skill_id}", tag="system_message"
                        )

                    skill_prompt = f"--- 技能指令: {matched_skill_id} ---\n{instruction}\n---"
                    # Avoid duplicate injection
                    if not any(skill_prompt in str(m.get("content", "")) for m in messages):
                        messages.insert(0, {"role": "system", "content": skill_prompt})

            # 4. LLM Call (Intent & Strategy)
            self.ui_print(f"Butler 正在思考 (第 {turn + 1} 轮)...", tag="system_message")

            # 检查是否需要视觉辅助
            vision_needed_keywords = ["看", "截图", "屏幕", "图片", "报错", "ui", "界面", "视窗"]
            image_b64 = None
            current_query = messages[-1]["content"]
            if isinstance(current_query, str) and any(
                k in current_query for k in vision_needed_keywords
            ):
                try:
                    from package.device import os_utils

                    self.ui_print("📸 正在捕获屏幕以进行视觉分析...", tag="system_message")
                    image_b64 = os_utils.capture_screen()
                except Exception as e:
                    self.logger.warning(f"Failed to capture screen for vision: {e}")

            nlu_result = self.nlu_service.extract_intent(current_query, history=messages[:-1])
            intent = nlu_result.get("intent", "unknown")
            entities = nlu_result.get("entities", {})

            if intent == "unknown":
                # Fallback to general chat if no clear tool intent
                resp = self.nlu_service.ask_llm(
                    current_query, history=messages[:-1], image_b64=image_b64
                )
                self.speak(resp)
                break

            # 5. Tool Dispatch (via unified IntentRegistry)
            self.ui_print(f"执行意图: {intent}", tag="system_message")
            output = ""

            # 特殊处理：workflow_create 需要 LLM 解析 DAG 步骤
            if intent == "workflow_create" and isinstance(entities.get("steps"), str):
                self.ui_print("🧠 正在根据您的描述生成 DAG 工作流...", tag="system_message")
                gen_prompt = (
                    "请将以下用户需求解析为 Butler DAG 工作流 JSON 结构。\n"
                    "格式要求: list of objects with {id, intent, entities, depends_on: [list of ids]}\n\n"
                    f"用户需求: {entities['steps']}"
                )
                steps_json = self.nlu_service.ask_llm(gen_prompt, use_habit=False)
                try:
                    match = re.search(r"(\[.*\])", steps_json, re.DOTALL)
                    if match:
                        entities["steps"] = json.loads(match.group(1))
                    else:
                        output = "Error: 无法从 AI 响应中解析出工作流结构。"
                        break
                except Exception as e:
                    output = f"Error: 工作流解析失败: {e}"
                    break

            # 特殊处理：interpreter 类意图需要中断循环
            if intent in ("xlsx_expert", "pdf_assistant") or self._should_use_interpreter(command):
                entities["command"] = command
                intent_registry.dispatch_by_llm_intent(
                    intent, container=self.container, entities=entities
                )
                break

            # 统一意图分发：所有已注册的 LLM handler 通过 dispatch_by_llm_intent 路由
            found, result = intent_registry.dispatch_by_llm_intent(
                intent, container=self.container, entities=entities, messages=messages
            )

            if found:
                output = result
            else:
                # 未注册的意图：走 legacy skill/extension 系统
                skill_id = (
                    intent
                    if intent in self.skill_manager.manifests
                    else self.skill_manager.match_skill(command)
                )
                if skill_id:
                    output = self.skill_manager.execute(
                        skill_id,
                        entities.get("operation") or entities.get("action") or "run",
                        entities=entities,
                        butler_app=self,
                    )
                    if isinstance(output, dict) and output.get("status") == "pending_confirmation":
                        self.speak(output["message"])
                        break
                else:
                    output = extension_manager.execute(intent, command=command, args=entities)

            # 6. Feedback Loop
            self.ui_print(f"工具输出: {str(output)[:200]}...", tag="system_message")

            # 自愈逻辑：如果输出包含错误，触发自愈分析
            if "Error" in str(output) or "失败" in str(output):
                self.ui_print(
                    "🧪 检测到执行异常，正在启动 AI 自愈分析并尝试自动修复...", tag="system_message"
                )
                healing_result = self.self_healing.analyze_failure(
                    str(output), {"intent": intent, "entities": entities}
                )
                strategy = healing_result.get("strategy")
                explanation = healing_result.get("explanation", "正在尝试自动修复。")

                self.ui_print(f"🩹 自愈方案 ({strategy}): {explanation}", tag="system_message")

                if strategy == "retry" and turn < max_turns - 1:
                    new_entities = healing_result.get("parameters", entities)
                    # 将重试指令注入对话，让下一轮循环执行
                    messages.append(
                        {
                            "role": "assistant",
                            "content": f"Execution failed. Retrying with parameters: {json.dumps(new_entities)}",
                        }
                    )
                    continue
                elif strategy == "fallback" and turn < max_turns - 1:
                    fallback_intent = healing_result.get("parameters", {}).get(
                        "tool", "general_chat"
                    )
                    messages.append(
                        {
                            "role": "assistant",
                            "content": f"Execution failed. Falling back to tool: {fallback_intent}",
                        }
                    )
                    # 可以在这里修改 intent 并继续，或者让下一轮循环根据 context 决定
                    continue

                output = f"{output}\n\n[自愈建议]: {explanation}"

            messages.append(
                {
                    "role": "assistant",
                    "content": f"I used tool '{intent}' and got: {json.dumps(output, ensure_ascii=False)}",
                }
            )

            # If the tool result looks like a final answer or we've reached a conclusion
            if "任务已完成" in str(output) or turn == max_turns - 1:
                final_resp = self.nlu_service.ask_llm(
                    "请基于以上工具执行结果，给用户一个最终答复。", history=messages
                )
                self.speak(final_resp)
                break


def _start_tui_panel(usb_screen) -> None:
    """启动 TUI 版本的 CommandPanel（Textual App）。"""
    butler = Butler(None, usb_screen, headless=False)
    all_tools = {
        t["name"]: t.get("path", t.get("module")) for t in extension_manager.get_all_tools()
    }
    panel = CommandPanel(
        program_mapping=butler.program_mapping,
        programs=all_tools,
        command_callback=butler.panel_command_handler,
    )

    # 退出时清理 butler.running 标记，触发后续等待循环结束
    def _on_exit():
        with contextlib.suppress(Exception):
            butler.running = False

    panel.set_on_exit(_on_exit)

    # butler.main() 启动语音/线程后立即返回（非阻塞）
    butler.main()

    # Textual App.run() 是阻塞式主循环
    # TTY 检测：非交互式 TTY 下给出明确提示（参考 Experience ID 1088872）
    import sys as _sys

    if not (_sys.stdin.isatty() and _sys.stdout.isatty()):
        print(
            "[Butler TUI] 警告：检测到非交互式终端（无 TTY）。"
            "TUI 界面需要在真实交互式终端中运行。请使用支持 ANSI 的终端（如 xterm/gnome-terminal/iterm2 等）重新运行。",
            file=_sys.stderr,
        )

    try:
        panel.run()
    except KeyboardInterrupt:
        _on_exit()


def main():
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--classic", "--admin", action="store_true", dest="classic")
    parser.add_argument(
        "--tui", action="store_true", dest="tui", help="使用终端 UI (Textual TUI) 替代桌面 GUI"
    )
    parser.add_argument("--skip-setup", action="store_true", help="跳过首次运行设置向导")
    parser.add_argument("command", nargs="?", help="Command to run, e.g., doctor")
    args = parser.parse_args()

    if args.command == "doctor":
        from butler.core.doctor import run_doctor

        run_doctor()
        return

    if not args.skip_setup:
        try:
            from butler.gui.startup_wizard import show_startup_wizard_if_needed

            show_startup_wizard_if_needed()
        except Exception as e:
            logger.warning("启动向导执行失败: %s", e)

    usb_screen = USBScreen(40, 8)
    if args.headless:
        butler = Butler(None, usb_screen, headless=True)
        butler.main()
        while butler.running:
            time.sleep(1)
        return

    # Show config wizard if in GUI mode and keys are missing
    from butler.gui.config_wizard import show_config_wizard_if_needed

    if show_config_wizard_if_needed():
        load_dotenv(override=True)

    # --- TUI 入口（显式 --tui 或 CommandPanel 已不再是 tk.Frame 时） ---
    try:
        import tkinter as _tk
    except ImportError:
        _tk = None
    _is_tk_frame = (
        _tk is not None and isinstance(CommandPanel, type) and issubclass(CommandPanel, _tk.Frame)
    )

    if args.tui or not _is_tk_frame:
        if args.classic and not args.tui and not _is_tk_frame:
            print(
                "[Butler] --classic/admin 模式：CommandPanel 已重构为 TUI(Textual) 版本，"
                "不再基于 tkinter。正在以 TUI 模式启动。若需原桌面 GUI，请回退版本或使用 "
                "frontend.program 现代入口。",
                file=__import__("sys").stderr,
            )
        _start_tui_panel(usb_screen)
        return

    if not args.classic:
        try:
            from frontend.program import modern_app

            modern_app.main()
            return
        except Exception as e:
            logger.warning("现代模式启动失败，回退到经典模式: %s", e)

    if tk is None:
        print(
            "错误: tkinter 未安装，无法启动 GUI 模式。请安装 python3-tk 或使用 tui/headless 模式。",
            file=sys.stderr,
        )
        sys.exit(1)
    root = tk.Tk()
    root.title("Butler 助手 [管理模式]")
    butler = Butler(root, usb_screen, headless=False)
    all_tools = {
        t["name"]: t.get("path", t.get("module")) for t in extension_manager.get_all_tools()
    }
    panel = CommandPanel(
        root,
        program_mapping=butler.program_mapping,
        programs=all_tools,
        command_callback=butler.panel_command_handler,
    )
    panel.pack(fill=tk.BOTH, expand=True)
    butler.main()
    root.mainloop()


if __name__ == "__main__":
    main()
