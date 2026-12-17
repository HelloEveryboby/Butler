"""
Butler Agent Runtime — 与 UI 解耦的纯 Agent 运行时。

灵感来源：OpenHands V1 SDK（无状态 Agent + 不可变 Conversation）和
Claude Code（LLM + 循环 + 工具极简模式）。

核心组件：
    - AgentRuntime: 纯 Agent 循环，接收 messages + tools，输出 events
    - ToolRegistry: JSON Schema 驱动的标准化工具注册
    - PermissionSystem: 三层权限 + glob 模式匹配
    - ContextManager: 四阶段上下文压缩管道
    - SubagentManager: 隔离上下文子代理委托
    - EventStream: 追加式事件日志 + 确定性重放
    - MCPClient: MCP 工具服务器集成
    - DockerSandbox: 容器级隔离执行环境
    - ButlerAgentBridge: 旧版 Butler 到新架构的适配层
"""

from .agent_runtime import AgentConfig, AgentRuntime
from .condenser import BudgetCondenser, Condenser, ImportanceScorer
from .context_manager import CompactionStage, ContextManager
from .event_stream import EventStream
from .permission import (
    PermissionConfig,
    PermissionDecision,
    PermissionMode,
    PermissionRule,
    PermissionSystem,
)
from .tool_registry import ToolExecutor, ToolRegistry
from .types import (
    ConversationState,
    Event,
    EventType,
    Message,
    PermissionLevel,
    StopReason,
    ToolCall,
    ToolDefinition,
    ToolResult,
)

try:
    from .subagent_manager import SubagentDefinition, SubagentManager
except ImportError:
    SubagentManager = None  # type: ignore
    SubagentDefinition = None  # type: ignore

try:
    from .mcp_client import MCPClient, MCPServerConfig
except ImportError:
    MCPClient = None  # type: ignore
    MCPServerConfig = None  # type: ignore

try:
    from .docker_sandbox import DockerSandbox
except ImportError:
    DockerSandbox = None  # type: ignore

try:
    from .butler_adapter import ButlerAgentBridge
except ImportError:
    ButlerAgentBridge = None  # type: ignore

__all__ = [
    # Types
    "Message",
    "ToolCall",
    "ToolResult",
    "Event",
    "EventType",
    "ConversationState",
    "ToolDefinition",
    "PermissionLevel",
    "StopReason",
    # Core
    "AgentRuntime",
    "AgentConfig",
    "ToolRegistry",
    "ToolExecutor",
    "PermissionSystem",
    "PermissionDecision",
    "PermissionMode",
    "PermissionConfig",
    "PermissionRule",
    "ContextManager",
    "CompactionStage",
    "SubagentManager",
    "SubagentDefinition",
    "EventStream",
    "Condenser",
    "BudgetCondenser",
    "ImportanceScorer",
    # Optional
    "MCPClient",
    "MCPServerConfig",
    "DockerSandbox",
    "ButlerAgentBridge",
]
