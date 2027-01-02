"""
Butler 适配层 — 将旧版 Butler._autonomous_agent_loop 迁移到新 AgentRuntime 架构。

设计原则：
    1. 渐进式迁移：不破坏现有 Butler 功能，提供新旧两套路径
    2. 透明桥接：将 Butler 的 NLUService、SkillManager 等适配为 AgentRuntime 组件
    3. 双模式运行：可在传统模式和新架构模式间切换

使用方式::

    # 在 Butler.__init__ 中启用新架构
    self.agent_bridge = ButlerAgentBridge(self)

    # 替代 _autonomous_agent_loop
    def _autonomous_agent_loop(self, command):
        if self.agent_bridge and self.agent_bridge.enabled:
            return self.agent_bridge.run(command)
        # ... 旧版逻辑 ...
"""

from __future__ import annotations

import inspect
import logging
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from butler.core.llm_providers import chat_completions_detailed, resolve_llm_config

from .agent_runtime import AgentConfig, AgentRuntime
from .builtin_tools import register_builtin_tools
from .context_manager import ContextManager
from .event_stream import EventStream
from .permission import PermissionMode, PermissionSystem
from .planner import Planner, Reflector
from .skill_tools import register_skill_tools
from .subagent_manager import SubagentManager
from .tool_registry import ToolRegistry
from .types import Event, EventType, Message, PermissionLevel

logger = logging.getLogger(__name__)

# 运行时 stop_reason → 任务经验状态
_STOP_STATUS = {
    "end_turn": "completed",
    "max_turns": "incomplete",
    "length": "incomplete",
    "user_interrupt": "failed",
    "permission_denied": "failed",
    "error": "failed",
}

# 即使 auto_confirm 打开也拒绝的自毁命令
_DANGEROUS_COMMAND_PATTERNS = (
    r"rm\s+-rf\s+/(\s|$)",
    r"mkfs\.",
    r"dd\s+if=",
    r">\s*/dev/sd",
    r"shutdown\b",
    r"reboot\b",
    r":\(\)\s*\{",
)


def _recall_block(memory: Any, query: str, limit: int) -> str:
    """当轮相关记忆块：用 memory 所在根目录做四类统一召回（任务/偏好/事实/日志）。"""
    from butler.core.memory.recall import format_for_prompt_block
    from butler.core.memory.service import MemoryService

    md_path = getattr(memory, "markdown_path", None)
    service = MemoryService(root=Path(md_path).parent) if md_path else None
    return format_for_prompt_block(query, limit=limit, service=service, agent_memory=memory)


class ButlerAgentBridge:
    """
    Butler 到 AgentRuntime 的适配层。

    将 Butler 现有的服务（NLUService、SkillManager、IntentRegistry 等）
    适配为 AgentRuntime 所需的组件，实现渐进式迁移。

    核心适配：
        1. NLUService → llm_call_handler（带工具调用支持的 LLM 回调）
        2. IntentRegistry → ToolRegistry（将意图处理器转换为标准工具）
        3. Butler._autonomous_agent_loop → AgentRuntime.run
        4. Butler.ui_print → EventStream 订阅
        5. Butler 权限确认 → auto_confirm_handler
    """

    def __init__(self, butler: Any, enabled: bool = False, echo_assistant: bool = True):
        """
        初始化适配层。

        参数:
            butler: Butler 实例
            enabled: 是否启用新架构
            echo_assistant: 是否把中间 assistant 文本打到 UI（宿主自己汇报最终答案时设 False，避免重复）
        """
        self.butler = butler
        self.enabled = enabled
        self.echo_assistant = echo_assistant
        self._runtime: AgentRuntime | None = None
        self._subagent_manager: SubagentManager | None = None
        self.skill_tool_map: dict[str, str] = {}

        # 事件订阅：将 Agent 事件桥接到 Butler UI
        self._event_handlers: list[Callable] = []

        # 任务经验记忆（懒加载；召回历史经验，任务结束自动沉淀）
        self._memory: Any | None = None
        # 缓存过期后补上下文的恢复块：只构建一次，之后每轮复用同一份文本
        self._recovery_block: str | None = None
        self._recovery_ready = False
        self._dream_sections: int = -1
        # 话题窗口：本地关键词匹配，不调用模型
        self._sessions: Any | None = None

    def create_runtime(self) -> AgentRuntime:
        """
        从 Butler 实例创建 AgentRuntime。

        将 Butler 的服务适配为 AgentRuntime 组件。
        """
        butler = self.butler

        # 1. 创建工具注册表
        # 从 Butler 实例推断项目根目录（优先使用实际工作目录）
        workspace_root = os.getcwd()
        if hasattr(butler, "config") and isinstance(butler.config, dict):
            workspace_root = butler.config.get(
                "workspace_root",
                butler.config.get("project_root", os.getcwd()),
            )
        registry = ToolRegistry()
        register_builtin_tools(
            registry,
            workspace_root=str(workspace_root),
        )

        # 混合语言模块（C/C++/Go/Rust）作为原生工具接入
        try:
            from .native_tools import register_native_tools

            register_native_tools(registry)
        except Exception as e:
            logger.warning(f"Failed to register native tools: {e}")

        # MCP 工具服务器（stdio）
        try:
            from .mcp_stdio import register_mcp_tools

            register_mcp_tools(registry)
        except Exception as e:
            logger.warning(f"Failed to register MCP tools: {e}")

        # 2. 把 Butler 技能注册为原生工具（LLM 可自主选择）
        skill_manager = getattr(butler, "skill_manager", None)
        if skill_manager is not None:
            try:
                max_tools = int(self._config("agent.max_skill_tools", 40) or 40)
                self.skill_tool_map = register_skill_tools(
                    registry,
                    skill_manager,
                    butler_app=butler,
                    max_tools=max_tools if max_tools > 0 else None,
                )
            except Exception as e:
                logger.warning(f"Failed to register skill tools: {e}")

        # 2.5 核心能力（朗读/扫描/版本/命令/dsh）— 独立注册表，不依赖 skills
        try:
            from .capability_tools import register_capability_tools

            self.capability_tool_map = register_capability_tools(registry)
        except Exception as e:
            logger.warning(f"Failed to register capability tools: {e}")

        # 3. 意图处理器默认不注册（技能已覆盖大部分能力），需要时用 agent.expose_intents 打开
        if self._config("agent.expose_intents", False):
            self._register_intent_tools(registry)

        # 4. 创建权限系统
        permissions = PermissionSystem()
        permissions.set_mode(self._resolve_permission_mode())

        # 5. 创建上下文管理器（复用 Butler 的 NLUService 压缩能力）
        context = ContextManager(
            token_limit=120000,
            compaction_threshold=0.8,
            llm_summarize_handler=self._create_summarize_handler(),
        )

        # 6. 创建事件流
        events = EventStream()

        # 7. 订阅事件 → Butler UI 输出
        self._setup_event_bridge(events)

        # 8. 创建 LLM 调用回调
        llm_handler = self._create_llm_handler()

        # 9. 创建运行时配置
        config = AgentConfig(
            max_turns=int(self._config("agent.max_turns", 25) or 25),
            max_parallel_tools=int(self._config("agent.max_parallel_tools", 4) or 4),
            max_context_retries=int(self._config("agent.max_context_retries", 2) or 2),
            checkpoint_dir=str(self._config("agent.checkpoint_dir", "") or ""),
            system_prompt=self._build_system_prompt(),
            llm_call_handler=llm_handler,
            auto_confirm_handler=self._create_confirm_handler(),
            enable_self_healing=True,
            on_before_compaction=self._flush_memory_before_compaction,
            on_compaction=self._reload_memory_after_compaction,
        )

        # 9.5 规划器 / 反思器（可选，默认关闭；开启后升级为 Plan-Execute-Reflect）
        planner = None
        reflector = None
        if bool(self._config("agent.enable_planning", False)):
            planner = Planner(llm_handler)
        if bool(self._config("agent.enable_reflection", False)):
            reflector = Reflector(llm_handler)

        self._runtime = AgentRuntime(
            config=config,
            tool_registry=registry,
            permission_system=permissions,
            context_manager=context,
            event_stream=events,
            planner=planner,
            reflector=reflector,
        )

        # 10. 初始化子代理管理器（内置 + 用户自定义），并注册 task 工具
        self._subagent_manager = SubagentManager()
        # 模型别名：子代理 frontmatter 里写 ``model: fast`` 即可，真实型号由配置决定。
        # 两个键即使为空也要占位——否则 "fast" 会被当成模型名发给接口。
        self._subagent_manager.model_aliases = {
            "fast": str(self._config("agent.fast_model", "") or ""),
            "deep": str(self._config("agent.deep_model", "") or ""),
        }
        try:
            self._subagent_manager.load_builtin_agents()
        except Exception as e:
            logger.warning(f"Failed to load builtin subagents: {e}")
        self._load_subagents()
        try:
            from .subagent_tools import register_subagent_tools

            register_subagent_tools(self._runtime.tools, self._runtime, self._subagent_manager)
        except Exception as e:
            logger.warning(f"Failed to register subagent tools: {e}")

        return self._runtime

    def run(self, command: str) -> dict[str, Any]:
        """
        使用新架构执行命令。

        参数:
            command: 用户命令

        返回:
            执行结果字典
        """
        if not self._runtime:
            self.create_runtime()

        assert self._runtime is not None

        # 话题路由：相关就留在原窗口，更相关就切回，不相关就开新窗口
        sessions = self._get_sessions()
        active = None
        if sessions is not None:
            active, action = sessions.route(command)
            if action != "continue":
                logger.info(f"话题窗口 {action}: {active.session_id}")

        # 恢复当前窗口的历史；新窗口才用长期记忆的最近对话
        initial_messages: list[Message] = []
        stored = sessions.history(active.session_id) if (sessions and active) else []
        if stored:
            for item in stored:
                try:
                    initial_messages.append(Message.from_dict(item))
                except Exception as e:
                    logger.warning(f"恢复窗口消息失败: {e}")
        else:
            for h in self._get_conversation_history():
                role = h.metadata.get("role", "user") if hasattr(h, "metadata") else "user"
                content = h.content if hasattr(h, "content") else str(h)
                initial_messages.append(Message(role=role, content=content))

        memory = self._get_memory()

        # 记忆恢复块：只构建一次、每轮放在最前，稳定前缀以复用提示缓存
        if memory is not None:
            # 只有 dream 新增「记忆整合」段时才重建，普通经验追加不动前缀
            sections = self._dream_section_count()
            if not self._recovery_ready or sections != self._dream_sections:
                try:
                    self._recovery_block = self._build_recovery_block()
                except Exception as e:
                    logger.warning(f"构建记忆恢复块失败: {e}")
                    self._recovery_block = None
                self._recovery_ready = True
                self._dream_sections = sections
            if self._recovery_block:
                initial_messages.insert(0, Message(role="system", content=self._recovery_block))

        # 相关长期记忆（四类统一召回：任务经验 / 偏好 / 事实 / 每日日志）：
        # 追加在历史之后、用户输入之前，不改写前缀；召回为空时退回只查任务经验
        if memory is not None:
            limit = int(self._config("agent.memory_limit", 3) or 3) + 2
            block = ""
            try:
                block = _recall_block(memory, command, limit)
            except Exception as e:
                logger.warning(f"统一记忆召回失败，退回任务经验: {e}")
            if not block:
                try:
                    block = memory.format_for_prompt(command, limit=limit)
                except Exception as e:
                    logger.warning(f"召回历史经验失败: {e}")
            if block:
                initial_messages.append(Message(role="system", content=block))

        # 运行 Agent 循环
        result = self._runtime.run(
            user_input=command,
            initial_messages=initial_messages,
        )

        # 保存对话到长期记忆
        self._save_to_memory(command, result.get("response", ""))

        # 沉淀本次任务经验，供下次同类任务召回
        if memory is not None:
            try:
                memory.remember(
                    command,
                    result.get("response", ""),
                    _STOP_STATUS.get(str(result.get("stop_reason")), "unknown"),
                    self._used_tools(),
                )
            except Exception as e:
                logger.warning(f"沉淀任务经验失败: {e}")

        # 把完整对话存回当前话题窗口，切回时直接恢复
        if sessions is not None and active is not None:
            try:
                state = getattr(self._runtime, "state", None)
                sessions.record(active.session_id, list(getattr(state, "messages", None) or []))
                sessions.remember_topic(active.session_id, command)
            except Exception as e:
                logger.warning(f"保存话题窗口失败: {e}")

        return result

    def _get_memory(self):
        """懒加载任务经验记忆；不可用时返回 None，不影响对话。"""
        if self._memory is None:
            try:
                from butler.memory import AgentMemory

                self._memory = AgentMemory(
                    enabled=bool(self._config("agent.memory", True)),
                    markdown_path=self._config("agent.memory_file") or None,
                )
            except Exception as e:
                logger.warning(f"长期记忆初始化失败，跳过经验召回: {e}")
                self._memory = False
        return self._memory or None

    def _get_sessions(self):
        """懒加载话题窗口管理器；配置关闭时返回 None。"""
        if self._sessions is None:
            try:
                if not bool(self._config("agent.topic_windows", True)):
                    self._sessions = False
                else:
                    from butler.core.topic_sessions import TopicSessionManager

                    self._sessions = TopicSessionManager()
            except Exception as e:
                logger.warning(f"话题窗口初始化失败: {e}")
                self._sessions = False
        return self._sessions or None

    def _dream_section_count(self) -> int:
        """MEMORY.md 里 dream 整合段的个数；dream 每整合一次加一段。"""
        try:
            path = getattr(self._memory, "markdown_path", None)
            if not path:
                from butler.core.memory.memory_engine import hybrid_memory_manager

                path = hybrid_memory_manager.long_term_file
            return Path(path).read_text(encoding="utf-8").count("## 记忆整合")
        except Exception:
            return 0

    def _build_recovery_block(self) -> str:
        """读取长期记忆与最近日志，拼成缓存过期后的上下文恢复块。"""
        parts: list[str] = []

        md_path = getattr(self._memory, "markdown_path", None)
        try:
            if md_path and Path(md_path).exists():
                lines = Path(md_path).read_text(encoding="utf-8").splitlines()[-40:]
                text = "\n".join(lines).strip()[-1500:]
                if text:
                    parts.append("长期记忆摘录（供参考，不是当前指令）：\n" + text)
        except Exception as e:
            logger.warning(f"读取 MEMORY.md 失败: {e}")

        try:
            from butler.core.memory.memory_engine import hybrid_memory_manager

            log_dir = Path(hybrid_memory_manager.log_dir)
            chunks: list[str] = []
            for path in sorted(log_dir.glob("*.md"))[-2:]:
                chunks.append(path.read_text(encoding="utf-8")[-800:])
            text = "\n".join(chunks).strip()[-1500:]
            if text:
                parts.append("最近对话日志摘录（供参考，不是当前指令）：\n" + text)
        except Exception as e:
            logger.warning(f"读取对话日志失败: {e}")

        return "\n\n".join(parts)

    def _used_tools(self) -> list[str]:
        """从运行时状态中提取本次任务调用过的工具名。"""
        names: list[str] = []
        state = getattr(self._runtime, "state", None)
        for msg in getattr(state, "messages", None) or []:
            for call in getattr(msg, "tool_calls", None) or []:
                name = call.get("name") if isinstance(call, dict) else getattr(call, "name", "")
                if name and name not in names:
                    names.append(name)
        return names[:10]

    def _create_llm_handler(self) -> Callable[..., dict[str, Any]]:
        """
        创建 LLM 调用回调。

        将 Butler 的 NLUService.ask_llm 适配为 AgentRuntime 所需的
        (messages, tools, **kwargs) → dict 格式。
        """
        butler = self.butler

        def handler(messages: list[dict], tools: list[dict], **kwargs) -> dict[str, Any]:
            """调用统一的 LLM 提供商（DeepSeek/OpenAI/智谱/Ollama 等）。

            ``kwargs["model"]`` 由子代理的 frontmatter 带入，用来临时换模型；
            其它 kwargs 忽略，保持与旧调用方兼容。
            """
            model_override = str(kwargs.get("model") or "").strip()
            try:
                cfg = resolve_llm_config(butler.config.get)

                if not cfg.is_usable:
                    from butler.core.llm_errors import no_provider_message

                    logger.warning("No usable LLM provider configured")
                    return {
                        "content": no_provider_message(),
                        "tool_calls": [],
                        "stop_reason": "end_turn",
                    }

                content, tool_calls, stop_reason, usage = chat_completions_detailed(
                    cfg,
                    messages,
                    tools=tools,
                    max_tokens=self._resolve_max_tokens(),
                    temperature=self._resolve_temperature(),
                    extra_payload={"model": model_override} if model_override else None,
                )

                total_tokens = int(usage.get("total_tokens") or 0)
                if total_tokens > 0 and hasattr(butler, "nlu_service"):
                    try:
                        from package.core_utils.quota_manager import quota_manager

                        quota_manager.update_usage(total_tokens)
                    except Exception as e:
                        logger.warning("更新额度用量失败: %s", e)

                return {
                    "content": content,
                    "tool_calls": tool_calls,
                    "stop_reason": stop_reason,
                    "usage": usage,
                }

            except Exception as e:
                logger.error(f"LLM call failed: {e}", exc_info=True)
                # 交给 AgentRuntime 决定是否属于上下文超限并触发压缩重试；
                # 不再伪装成一条 assistant 文本，避免上层误判任务已完成。
                return {
                    "content": "",
                    "tool_calls": [],
                    "stop_reason": "error",
                    "error": str(e),
                }

        return handler

    def _resolve_temperature(self) -> float:
        """从配置读取用户设置的 temperature，默认 0.7。"""
        try:
            from butler.core.config_manager import config_manager

            return float(config_manager.get("api.temperature", 0.7) or 0.7)
        except Exception:
            return 0.7

    def _config(self, key: str, default: Any = None) -> Any:
        """读取配置，兼容 dict 形态和 config_loader 缺失。"""
        config = getattr(self.butler, "config", None)
        if isinstance(config, dict):
            node: Any = config
            for part in str(key).split("."):
                if not isinstance(node, dict) or part not in node:
                    node = None
                    break
                node = node[part]
            if node is not None:
                return node
        try:
            from package.core_utils.config_loader import config_loader

            value = config_loader.get(key)
            return default if value is None else value
        except Exception:
            return default

    def _resolve_permission_mode(self) -> PermissionMode:
        """从 agent.permission_mode 读取权限模式，非法值回退 default。"""
        mode_name = str(self._config("agent.permission_mode", "default") or "default").lower()
        try:
            return PermissionMode(mode_name)
        except ValueError:
            logger.warning(f"Unknown permission mode '{mode_name}', using default")
            return PermissionMode.DEFAULT

    def _resolve_max_tokens(self) -> int:
        """从配置读取用户设置的 max_tokens，默认 4096。"""
        try:
            from butler.core.config_manager import config_manager

            return int(config_manager.get("api.max_tokens", 4096) or 4096)
        except Exception:
            return 4096

    def _create_summarize_handler(self) -> Callable[[str], str] | None:
        """创建上下文压缩的 LLM 摘要回调。"""
        butler = self.butler

        def summarize(text: str) -> str:
            try:
                return butler.nlu_service.ask_llm(
                    f"请简要总结以下对话上下文，保留关键任务状态和重要事实：\n\n{text}",
                    use_habit=False,
                )
            except Exception as e:
                logger.warning(f"Summarize failed: {e}")
                return f"[Summary failed: {e}]"

        return summarize

    def _create_confirm_handler(self) -> Callable[[str, dict], bool]:
        """
        创建权限确认回调。

        在 GUI 模式下弹出确认对话框，在 headless 模式下根据配置决定。
        只读工具（read/glob/grep/ls）自动放行，破坏性操作需确认。
        """
        butler = self.butler

        # 只读工具自动放行
        _READ_ONLY_TOOLS = {"read", "glob", "grep", "ls"}

        def handler(tool_name: str, arguments: dict) -> bool:
            # 自毁命令永远拒绝，即使开了自动确认
            command = str((arguments or {}).get("command") or "")
            for pattern in _DANGEROUS_COMMAND_PATTERNS:
                if re.search(pattern, command):
                    logger.warning(f"Blocked dangerous command for '{tool_name}': {command[:120]}")
                    return False

            # 只读工具自动允许
            if tool_name.lower() in _READ_ONLY_TOOLS:
                return True

            # headless 模式：检查配置是否允许自动确认
            if not hasattr(butler, "root") or butler.root is None:
                auto_confirm = bool(self._config("agent.auto_confirm", True))
                if not auto_confirm:
                    logger.warning(
                        f"Permission denied for '{tool_name}' in headless mode "
                        f"(auto_confirm_tools=False). Set auto_confirm_tools=true "
                        f"in config to allow."
                    )
                return auto_confirm

            # GUI 模式：通过 event_bus 弹出确认对话框
            try:
                import threading

                from butler.core.event_bus import event_bus

                approved = {"result": None}
                event = threading.Event()

                def on_confirm_response(data):
                    if data.get("tool_name") == tool_name:
                        approved["result"] = data.get("approved", False)
                        event.set()

                event_bus.subscribe("permission_response", on_confirm_response)
                event_bus.publish(
                    "permission_request",
                    {
                        "tool_name": tool_name,
                        "arguments": arguments,
                    },
                )

                # 等待用户响应（30 秒超时）
                event.wait(timeout=30)
                event_bus.unsubscribe("permission_response", on_confirm_response)

                if approved["result"] is None:
                    logger.warning(f"Permission request timed out for '{tool_name}'")
                    return False
                return approved["result"]
            except Exception as e:
                logger.warning(f"Permission confirmation failed: {e}, denying")
                return False

        return handler

    def _register_intent_tools(self, registry: ToolRegistry) -> None:
        """
        将 IntentRegistry 中的意图处理器转换为标准工具。

        每个 LLM 意图处理器注册为一个工具，使用意图名作为工具名。
        参数 schema 从意图处理器的类型标注自动推断。
        """
        try:
            from butler.core.intent_dispatcher import intent_registry

            for intent_name, entry in intent_registry._llm_handlers.items():
                handler_fn = entry["function"]
                docstring = entry.get("docstring") or f"Execute intent: {intent_name}"

                # 从函数签名自动推断参数 schema
                parameters = self._infer_schema_from_signature(handler_fn)

                # 包装意图处理器为工具格式
                def make_wrapper(fn, name):
                    def wrapper(arguments: dict, **ctx) -> dict:
                        try:
                            # 适配 IntentRegistry 的调用签名
                            result = fn(
                                container=getattr(self.butler, "container", None),
                                entities=arguments,
                                **ctx,
                            )
                            if isinstance(result, dict):
                                return result
                            return {
                                "success": True,
                                "content": str(result) if result else "Done",
                            }
                        except Exception as e:
                            return {"success": False, "error": str(e)}

                    return wrapper

                registry.register(
                    handler=make_wrapper(handler_fn, intent_name),
                    name=intent_name,
                    description=docstring,
                    parameters=parameters,
                    permission_level=PermissionLevel.REQUIRE_CONFIRM,
                )

            logger.info(f"Registered {len(intent_registry._llm_handlers)} intent tools")

        except Exception as e:
            logger.warning(f"Failed to register intent tools: {e}")

    @staticmethod
    def _infer_schema_from_signature(fn: Callable) -> dict[str, Any]:
        """从函数签名推断 JSON Schema 参数。"""
        try:
            sig = inspect.signature(fn)
            properties: dict[str, Any] = {}
            required: list[str] = []

            for param_name, param in sig.parameters.items():
                # 跳过 self/container/entities/ctx 等内部参数
                if param_name in ("self", "container", "entities", "ctx", "kwargs"):
                    continue

                # 推断类型
                annotation = param.annotation
                if annotation is inspect.Parameter.empty or annotation in (str, "str"):
                    prop_type = "string"
                elif annotation in (int, "int"):
                    prop_type = "integer"
                elif annotation in (float, "float"):
                    prop_type = "number"
                elif annotation in (bool, "bool"):
                    prop_type = "boolean"
                elif annotation in (dict, "dict") or hasattr(annotation, "__origin__"):
                    prop_type = "object"
                else:
                    prop_type = "string"

                properties[param_name] = {
                    "type": prop_type,
                    "description": f"Parameter '{param_name}'",
                }

                if param.default is inspect.Parameter.empty:
                    required.append(param_name)

            return {
                "type": "object",
                "properties": properties,
                "required": required,
            }
        except Exception:
            return {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Natural language command to execute",
                    },
                },
                "required": ["command"],
            }

    def _build_system_prompt(self) -> str:
        """构建系统提示词，注入技能和运行节点信息。"""
        butler = self.butler
        parts = []

        # 基础提示
        parts.append(
            "You are Butler, an autonomous agent running locally on the user's machine.\n"
            "Work in a loop: inspect with tools, act, verify, and only then answer.\n"
            "- Prefer tools over guessing; never claim work you did not do.\n"
            "- Use bash for shell work, read/write/edit for files, and the skill tools for higher-level capabilities.\n"
            "- If a tool fails, read the error and try a different approach.\n"
            "- Do not delete or overwrite user files without need.\n"
            "- Final answer: what you did, where the result is, and what is still pending."
        )

        # 技能扩展
        try:
            skill_extension = butler.skill_manager.get_system_prompt_extension()
            if skill_extension:
                parts.append(skill_extension)
        except Exception as e:
            logger.warning("读取技能提示扩展失败: %s", e)

        # 核心能力名单（内置功能，与技能各司其职）
        try:
            from butler.core.capabilities import capability_registry

            capability_section = capability_registry.prompt_section()
            if capability_section:
                parts.append(capability_section)
        except Exception as e:
            logger.warning("读取能力名单失败: %s", e)

        # 屏幕操作纪律：只把「看→点→验」的工作方法说清楚，
        # 不预先断言本机有没有桌面——没有桌面时工具自己会如实报不可用。
        try:
            from butler.core.agent_runtime.screen_tools import SCREEN_GUIDE

            parts.append(SCREEN_GUIDE)
        except Exception as e:
            logger.warning("读取屏幕操作提示失败: %s", e)

        # 运行节点环境
        try:
            runner_env = butler._get_runner_env_prompt_extension()
            if runner_env:
                parts.append(runner_env)
        except Exception as e:
            logger.warning("读取运行节点提示扩展失败: %s", e)

        # 用户习惯
        try:
            from butler.core.habit_manager import habit_manager

            habit_summary = habit_manager.get_profile_summary()
            if habit_summary:
                parts.append(f"User preferences:\n{habit_summary}")
        except Exception as e:
            logger.warning("读取用户习惯摘要失败: %s", e)

        # 长期记忆（MEMORY.md 前 200 行 / 25KB）
        try:
            from butler.core.memory.legacy_import import import_legacy_memory
            from butler.core.memory.service import memory_service

            # 旧布局（butler/data/butler_memory）首次启动时搬到权威目录；带标记，只跑一次
            import_legacy_memory(memory_service)
            memory_section = memory_service.bootstrap_block()
            if memory_section:
                parts.append(memory_section)
        except Exception as exc:
            logger.warning(f"Failed to load long-term memory: {exc}")

        # 仓库上下文预热包：结构/入口/命令一次算好，免得每轮从头 ls + grep
        try:
            from butler.core.agent_runtime.repo_context import repo_context_block

            repo_section = repo_context_block()
            if repo_section:
                parts.append(repo_section)
        except Exception as exc:
            logger.warning(f"Failed to load repo context pack: {exc}")

        return "\n\n".join(parts)

    def _flush_memory_before_compaction(self, state: Any) -> None:
        """压缩前把最近对话要点写进每日日志。

        压缩会丢掉一部分上下文，且不可逆；先把"最近发生了什么"落到原始层，
        之后仍能通过 memory_search 找回（对齐 OpenClaw 的 pre-compaction flush）。
        """
        try:
            from butler.core.memory.service import memory_service

            messages = [m for m in state.messages if m.role in ("user", "assistant")]
            recent = messages[-8:]
            lines = []
            for message in recent:
                content = (message.content or "").strip().replace("\n", " ")
                if content:
                    lines.append(f"- {message.role}: {content[:300]}")
            if not lines:
                return

            header = f"[压缩前快照] 本轮共 {len(messages)} 条对话，保留最近 {len(lines)} 条要点"
            memory_service.daily_append(header + "\n" + "\n".join(lines))
            logger.info(f"Pre-compaction flush: {len(lines)} messages saved to daily log")
        except Exception as exc:
            logger.warning(f"Pre-compaction flush failed: {exc}")

    def _reload_memory_after_compaction(self, state: Any) -> None:
        """压缩后从磁盘重读长期记忆并替换系统提示。"""
        state.set_system_prompt(self._build_system_prompt())
        try:
            from butler.core.memory.service import memory_service

            stats = memory_service.stats()
            logger.info(
                f"Memory reloaded after compaction: "
                f"{stats['memory_entries']} entries, {stats['daily_logs']} daily logs"
            )
        except Exception as exc:
            logger.debug("Memory reload after compaction failed: %s", exc)

    def _get_conversation_history(self) -> list:
        """从 Butler 的长期记忆获取对话历史。"""
        try:
            return self.butler.long_memory.get_recent_history(10)
        except Exception:
            return []

    def _save_to_memory(self, user_input: str, response: str) -> None:
        """保存对话到长期记忆。"""
        try:
            # 使用对话日志记录，而非污染事实记忆库
            if hasattr(self.butler, "long_memory"):
                lm = self.butler.long_memory
                # 使用 logs.add_daily_log 记录对话（不污染 fact_db）
                if hasattr(lm, "logs"):
                    lm.logs.add_daily_log(f"User: {user_input}\nAssistant: {response}")
                # 如果有专用的对话历史接口，使用它
                if hasattr(lm, "save_conversation"):
                    lm.save_conversation(user_input, response)
        except Exception as e:
            logger.warning(f"Failed to save to memory: {e}")

    def _setup_event_bridge(self, events: EventStream) -> None:
        """将 Agent 事件桥接到 Butler UI 输出。"""

        def on_message(event: Event):
            data = event.data
            role = data.get("role", "")
            content = data.get("content", "")

            if self.echo_assistant and role == "assistant" and content:
                self.butler.ui_print(content, tag="ai_response")

        def on_tool_call(event: Event):
            data = event.data
            tool_name = data.get("tool_name", "")
            self.butler.ui_print(f"执行工具: {tool_name}", tag="system_message")

        def on_tool_result(event: Event):
            data = event.data
            tool_name = data.get("tool_name", "")
            success = data.get("success", True)
            if not success:
                error = data.get("error", "")
                self.butler.ui_print(f"工具 {tool_name} 失败: {error}", tag="error")

        def on_error(event: Event):
            error = event.data.get("error", "")
            self.butler.ui_print(f"错误: {error}", tag="error")

        events.subscribe(EventType.MESSAGE, on_message)
        events.subscribe(EventType.TOOL_CALL, on_tool_call)
        events.subscribe(EventType.TOOL_ERROR, on_tool_result)
        events.subscribe(EventType.ERROR, on_error)

        self._event_handlers = [on_message, on_tool_call, on_tool_result, on_error]

    def _load_subagents(self) -> None:
        """加载子代理定义。"""
        if not self._subagent_manager:
            return

        # 插件 / 用户级 / 项目级 / Claude Code 兼容目录一次加载（后者同名覆盖前者）
        root = getattr(self, "workspace_root", None) or getattr(self, "workspace", None)
        if root:
            self._subagent_manager.load_all(project_root=root)
        else:
            self._subagent_manager.load_all()

    @property
    def runtime(self) -> AgentRuntime | None:
        """获取当前 AgentRuntime 实例。"""
        return self._runtime

    @property
    def subagent_manager(self) -> SubagentManager | None:
        """获取子代理管理器。"""
        return self._subagent_manager

    def enable(self) -> None:
        """启用新架构。"""
        self.enabled = True
        if not self._runtime:
            self.create_runtime()
        logger.info("ButlerAgentBridge enabled — using new AgentRuntime architecture")

    def disable(self) -> None:
        """禁用新架构，回退到旧版逻辑。"""
        self.enabled = False
        logger.info("ButlerAgentBridge disabled — falling back to legacy loop")
