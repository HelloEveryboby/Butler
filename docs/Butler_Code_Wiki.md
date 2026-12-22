# Butler Code Wiki

> **源码快照**：`HelloEveryboby/Butler`，提交 `aa2ed3f8d63f7413b46fd793ae9fa5f0926f56d9`（2026-12-22）。
> **文档范围**：以当前源码为准，说明整体架构、模块职责、关键类与函数、内部/外部依赖、数据流、运行与验证方式。行号只对该快照有效。
> **阅读约定**：文中“完整应用”指 `butler.butler_app.Butler`；“轻量运行时”指 `butler.core.runtime.ButlerRuntime`。二者在当前版本并存，不是同一个类的两个别名。

## 目录

1. [项目概述](#1-项目概述)
2. [总体架构](#2-总体架构)
3. [仓库目录与职责边界](#3-仓库目录与职责边界)
4. [启动入口与运行时装配](#4-启动入口与运行时装配)
5. [Agent 核心运行时](#5-agent-核心运行时)
6. [技能、核心能力与旧意图系统](#6-技能核心能力与旧意图系统)
7. [记忆系统](#7-记忆系统)
8. [定时任务、Dream 与自治服务](#8-定时任务dream-与自治服务)
9. [BHL 混合语言链路](#9-bhl-混合语言链路)
10. [API、Runner 与用户界面](#10-apirunner-与用户界面)
11. [通用包与内置业务模块](#11-通用包与内置业务模块)
12. [配置与数据持久化](#12-配置与数据持久化)
13. [依赖关系](#13-依赖关系)
14. [安装、配置与运行](#14-安装配置与运行)
15. [测试、质量门与构建](#15-测试质量门与构建)
16. [扩展开发指南](#16-扩展开发指南)
17. [关键类与函数索引](#17-关键类与函数索引)
18. [当前实现边界与维护注意事项](#18-当前实现边界与维护注意事项)
19. [相关文档](#19-相关文档)

---

## 1. 项目概述

### 1.1 定位

Butler 是一个本地优先的智能管家/数字员工系统。Python 负责进程编排、模型调用、工具执行、持久化与用户界面；C/C++、Go、Rust 以及解释型语言模块通过 BHL（Butler Hybrid-Link）接入，用于系统工具、计算、并发网络、记忆检索和加密等任务。

当前代码库同时包含：

- 原生 LLM tool-calling Agent，以及仍保留的旧意图分发链；
- 桌面/TUI/无头完整应用，以及较轻量的 API 运行时；
- 可热加载的 Skills、独立的核心能力注册表和旧式 PackageLoader；
- Markdown、SQLite FTS5、可选 Redis/Zvec 和 Go 原生检索组成的记忆体系；
- REST/Web UI、Runner WebSocket、浏览器翻译扩展和硬件抽象；
- 文档、媒体、系统维护、网络、安全等大量内置业务模块。

### 1.2 技术栈

| 层 | 主要技术 | 代码依据 |
| --- | --- | --- |
| 核心语言 | Python 3.10+ | `pyproject.toml` |
| Agent/配置 | dataclass、Pydantic、OpenAI 兼容 Chat Completions | `butler/core/agent_runtime/`、`butler/core/config_model.py`、`butler/core/llm_providers.py` |
| API | FastAPI、Uvicorn、Bearer Token、TLS、AES-256-GCM 应用层信封 | `butler/core/api.py`、`butler/core/e2e_crypto.py` |
| 实时节点 | `websockets`、asyncio、HMAC-SHA256、可选 WSS/E2E | `butler/core/runner_server.py` |
| 本地存储 | SQLite、FTS5、JSON/JSONL、Markdown、文件 blob | `butler/core/memory/`、`butler/core/cron/store.py`、`butler/core/agent_runtime/checkpoints.py` |
| 终端 UI | Textual、Rich | `butler/tui/main.py` |
| Web UI | 原生 TypeScript、fetch、Bun 构建；无前端运行时框架 | `web/` |
| 浏览器扩展 | Chrome MV3、TypeScript、WebSocket | `frontend/translate/` |
| 混合语言 | C、C++、Go、Rust、Node.js、Shell；JSON-RPC 2.0 行协议 | `programs/`、`butler/core/hybrid_*.py` |
| 质量工具 | pytest、Ruff、mypy、GitHub Actions | `tests/`、`.github/workflows/ci.yml` |

### 1.3 规模快照

当前提交有 1135 个受 Git 跟踪的文件，其中 Python 721 个。受控文件主要分布于 `butler/`（401）、`package/`（262）、`programs/`（116）、`tests/`（87）和 `skills/`（58）。这些数字仅表示仓库规模，不表示启动时会导入全部模块；大量功能采用延迟导入或按需启动。

---

## 2. 总体架构

### 2.1 分层视图

```mermaid
flowchart TB
    subgraph Interface[交互与接入层]
        CLI[统一 CLI]
        TUI[Textual TUI]
        Web[静态 Web 面板]
        REST[FastAPI REST]
        RunnerUI[Runner WebSocket]
        Ext[浏览器翻译扩展]
    end

    subgraph Host[应用宿主层]
        Launcher[butler_launcher / python -m butler]
        Full[Butler 完整应用]
        Light[ButlerRuntime 轻量运行时]
        Job[UI ChatJob 后台作业]
    end

    subgraph Agent[智能体层]
        Runtime[AgentRuntime]
        Adapter[ButlerAgentBridge]
        Employee[Agent 数字员工]
        Tools[ToolRegistry / Builtin Tools]
        Perms[PermissionSystem]
        Context[ContextManager / EventStream]
        Sub[SubagentManager / MCP]
    end

    subgraph Domain[领域服务层]
        Skills[SkillManager]
        Caps[CapabilityRegistry]
        Memory[MemoryService / UnifiedMemoryEngine / AgentMemory]
        Cron[ScheduleStore / SchedulerRunner]
        Dream[DreamEngine / DreamOrchestrator]
        Legacy[IntentRegistry / Workflow / EventBus]
    end

    subgraph Integration[集成与基础设施层]
        BHL[HybridHub / HybridLinkClient]
        Native[programs 多语言 worker]
        Packages[package 通用包]
        Vault[SecretVault / API Token]
        DB[(SQLite / Markdown / JSON / Blob)]
        LLM[云端或本地 OpenAI 兼容模型]
    end

    CLI --> Launcher
    TUI --> Full
    Launcher --> Full
    Launcher --> Light
    REST --> Full
    REST --> Light
    Web --> REST
    REST --> Job
    Full --> Adapter
    Light --> Employee
    Job --> Employee
    Adapter --> Runtime
    Employee --> Runtime
    Runtime --> Tools
    Runtime --> Perms
    Runtime --> Context
    Runtime --> Sub
    Runtime --> LLM
    Tools --> Skills
    Tools --> Caps
    Tools --> BHL
    Tools --> Memory
    Tools --> Cron
    Skills --> Packages
    Caps --> Packages
    BHL --> Native
    Full --> Legacy
    Full --> Dream
    Light --> Cron
    Light --> Dream
    Skills --> DB
    Memory --> DB
    Cron --> DB
    REST --> Vault
    RunnerUI --> Full
    Ext --> Packages
```

### 2.2 各层职责

| 层 | 职责 | 不应承担的职责 |
| --- | --- | --- |
| 交互与接入层 | 解析命令、展示状态、鉴权、HTTP/WebSocket 协议适配 | 直接复制 Agent 循环或领域存储逻辑 |
| 应用宿主层 | 初始化服务、启动/停止线程、组织生命周期 | 实现具体文件、网络或文档算法 |
| 智能体层 | LLM 对话、工具调用、权限、上下文、事件、预算和会话 | 绑定某个 GUI 或直接操作界面控件 |
| 领域服务层 | 技能、记忆、调度、工作流、做梦和核心能力 | 依赖某种前端渲染方式 |
| 集成与基础设施层 | 外部模型、原生进程、通用包、数据库、密钥和操作系统交互 | 决定用户交互策略 |

### 2.3 两套应用宿主

| 维度 | `Butler` 完整应用 | `ButlerRuntime` 轻量运行时 |
| --- | --- | --- |
| 入口 | `butler tui`、无参数的 `butler`、`butler headless`、Docker 默认 CMD | `butler api` / `butler start` |
| 主类 | `butler/butler_app.py:83` 的 `Butler` | `butler/core/runtime.py:19` 的 `ButlerRuntime` |
| 初始化范围 | 长记忆、NLU、语音、技能监控、Dream、主动代理、工作流、自愈、HAL、Runner、REST、DI 容器 | 数据迁移、PackageLoader、MemoryManager、Agent、轻量工作流、后台调度、Dream、定时任务、REST |
| Agent 接线 | `ButlerAgentBridge` 包装完整应用服务；失败可回退旧意图循环 | 直接构造 `butler.agent.agent.Agent` |
| Runner Server | 启动，默认 `127.0.0.1:8000` | 不由此类创建 |
| API 形态 | 后台线程启动 `butler.core.api.app` | 创建外层 FastAPI，提供 `/api/task` 等，再挂载 `butler.core.api.app` |
| 适用场景 | 语音、硬件、完整桌面/终端体验和 KAIROS 后台服务 | 只需数字员工、计划任务和 HTTP/Web 面板的服务进程 |

**重要结论：**`butler start` 并不是 `butler headless` 的同义词。前者走 `ButlerRuntime`，后者走完整的 `Butler`。

---

## 3. 仓库目录与职责边界

### 3.1 顶层目录

```text
Butler/
├── butler/                 # 主 Python 包、应用宿主、核心服务与界面
│   ├── core/               # Agent、记忆、技能、调度、BHL、API、系统能力
│   ├── agent/              # 数字员工 Agent 门面及任务持久化
│   ├── agent_runtime/      # 实际核心循环位于 core/agent_runtime/
│   ├── memory/             # 轻量运行时的短期/长期 MemoryManager
│   ├── package_runtime/    # 旧式 manifest.json 包安装/注册/执行
│   ├── workflow/           # 轻量 YAML 工作流
│   ├── cli/                # python -m butler 的子命令实现
│   ├── tui/                # Textual 终端界面
│   └── gui/                # Tkinter 配置与经典界面支持
├── package/                # 可复用通用包：文档、文件、网络、安全、设备等
├── programs/               # BHL/HBL 多语言模块及 manifest.json
├── skills/                 # One Folder = One Skill；用户可独立调用的扩展
├── web/                    # TypeScript 客户端、定时任务控制台和主面板
├── frontend/translate/     # Chrome MV3 双语翻译扩展
├── config/                 # YAML/JSON 配置及兼容配置代码
├── data/                   # 运行时数据库、记忆、快照、账本、通知等
├── bin/                    # 跨平台安装/启动/统一命令脚本
├── scripts/                # 安装、契约导出、文档检查等开发脚本
├── tests/                  # pytest 单元与集成测试
├── verification/           # 额外场景验证脚本
├── capabilities/           # 自动生成的能力清单，不应手工维护
├── docs/                   # 项目文档；index.md 是唯一文档目录
├── Dockerfile              # 多阶段 Python 镜像
└── docker-compose.yml      # API/Runner/UI 端口与数据卷编排
```

### 3.2 “代码应该放哪里”的判断

| 新代码性质 | 推荐位置 | 原因 |
| --- | --- | --- |
| Agent 基础设施、记忆、校验、Key 管理、语音、系统能力 | `butler/core/` | 属于底层能力，不应再包一层 Skill |
| 用户可单独触发、可热插拔的完整功能 | `skills/<name>/` | 由 SkillManager 发现和暴露给模型/用户 |
| C/C++/Go/Rust/TS/JS/Shell 专用实现 | `programs/<name>/` | 通过 manifest 和 BHL 接入 |
| 可复用的文档、文件、网络、安全、设备算法 | `package/<domain>/` | 与 Butler 编排逻辑解耦 |
| 可安装、带旧式 `manifest.json` 和 `run()` 的包 | `butler/package_runtime/` 管理的安装目录 | 与 Skills 是另一套兼容机制，新增功能优先不要混用 |

---

## 4. 启动入口与运行时装配

### 4.1 命令路由

统一命令链路为：

```text
bin/butler
  └─ python butler_launcher.py
       ├─ 界面/服务/管理命令 → python -m butler → butler/__main__.py
       └─ 其他功能命令       → python butler_cli.py
```

关键入口：

| 文件/函数 | 职责 |
| --- | --- |
| `butler_launcher.py:49` `main()` | 按首个参数分流；固定子进程 cwd 为仓库根；通过 `BUTLER_INVOKE_CWD` 保留调用者目录 |
| `butler/__main__.py:25` `main()` | 分发 `tui/gui/web/headless/api/agent/hybrid/package/config/init/doctor/dream/...` |
| `butler_cli.py:60` 附近的参数解析 | 功能型 CLI：技能、插件、子代理、文档、网络、系统维护、`open` 等 |
| `pyproject.toml` 的 `project.scripts` | 安装后将 `butler` 映射到 `butler.__main__:main`；克隆开发模式也可使用 `bin/butler` |

### 4.2 主要启动命令

| 命令 | 实际路径 | 说明 |
| --- | --- | --- |
| `butler` / `butler tui` | `run_tui()` → `Butler(..., headless=True)` → `butler.main()` | TUI 内部仍启动完整后台服务；初始化失败时界面可进入演示模式 |
| `butler start` / `butler api` | `_launch_api()` → `ButlerRuntime.start()` | 启动轻量运行时和 REST 网关 |
| `butler headless` | `_launch_headless()` → `Butler.main()` | 完整后台应用，无前台 UI，包含 Runner |
| `butler agent run <role> <task>` | `butler.cli.agent_cmd` → `Agent.run_task()` | 独立数字员工任务，不启动完整语音/硬件应用 |
| `butler open` | `butler.cli.open_cmd.run_open()` | 生成/读取 `data/api_token`，打开带 `#t=` 的本地面板地址 |
| `butler hybrid ...` | `butler.cli.hybrid_cmd.run_hybrid()` | BHL 状态、构建、调用和脚手架 |
| `butler gui` | `butler_app_enhanced.main()` | 经典 Tkinter 路径 |
| `butler web` | 指向 `frontend.program.modern_app` | 当前快照缺少该模块，属于遗留入口，见第 18 节 |

### 4.3 完整应用 `Butler` 的初始化顺序

`Butler.__init__()`（`butler/butler_app.py:83-252`）大致执行：

1. 创建 `ResourceManager`，执行环境预检并加载 `.env`；
2. 尝试检测 STM32，失败时进入纯软件模式；
3. 从 `ConfigLoader` 取得强类型配置的字典快照，加载 `prompts.json` 和 `program_mapping.json`；
4. `_initialize_long_memory()`：按条件尝试 Redis、Zvec，最终可回退 SQLite，再包成 `UnifiedMemoryEngine`；
5. 创建 `NLUService`、`VoiceService`、`SkillManager`、`LocalNLU`、`TeamManager`；
6. 创建 `DreamEngine`、`ProactiveAgent`、`FocusMode`、`SensingAPI`、完整 `WorkflowEngine` 和 `SelfHealing`；
7. 启动 display server，注册周期任务并启动旧 `CronScheduler`；
8. 启动 `HybridLinkClient` 形式的 `hybrid_sysutil` 和 `StandaloneManager`；
9. 初始化 `SecretVault`，创建并启动 `RunnerServer`；
10. 在后台线程启动 `butler.core.api` REST 网关；
11. 创建 `DualLayerEncryptor`，回注解释器，构建 `AppContainer`；
12. 创建 `ButlerAgentBridge`；默认 `agent.runtime=true`，构造失败时保留旧意图循环；
13. 按 `agent.scheduler_autostart` 决定是否启动主动代理调度器。

`Butler.main()`（`butler/butler_app.py:1154`）再执行资源下载、临时文件清理、语音监听、自动交换机和 UI 状态循环。

### 4.4 轻量运行时 `ButlerRuntime` 的初始化顺序

`ButlerRuntime.init()`（`butler/core/runtime.py:42-86`）执行：

1. 生命周期切换为 `STARTING`；
2. `run_all_migrations()` 执行 `package/storage_hub/migrations/*.sql`；
3. 创建 `PackageLoader`、`MemoryManager`、`Agent`、轻量 `WorkflowEngine`；
4. 向 `BackgroundScheduler` 注册 60 秒心跳；
5. 每 4 小时检查一次 Dream，Dream 内部另有 24 小时冷却；
6. 每 60 秒调用 `SchedulerRunner.tick()`，并安装真实 Agent 定时任务执行器；
7. 生命周期切换为 `RUNNING`。

`start()` 随后启动后台线程、执行 `startup_catch_up()`，最后由 `_start_api_server()` 阻塞运行 Uvicorn。

### 4.5 三条主要任务调用链

**TUI/完整应用对话：**

```text
用户输入
→ ButlerTUI.command_callback
→ Butler.panel_command_handler()
→ 后台线程 _dispatch_command("text", ...)
→ Butler.handle_user_command()
→ Butler._autonomous_agent_loop()
→ ButlerAgentBridge.run()               # agent.runtime=true 时
→ AgentRuntime.run()
→ LLM ⇄ 工具调用循环
→ Butler.speak()/ui_print()
→ EventBus → TUI
```

**Web 面板对话：**

```text
POST /api/features/ui/chat/start
→ ui_api._chat_start()
→ ui_chat.start() 创建 ChatJob 和后台线程
→ Agent(role=..., memory=AgentMemory())
→ Agent.run_task(session_id=...)
→ AgentRuntime.run()
→ EventStream 同步映射为 ChatJob.steps
→ 前端轮询 ui/chat/poll
```

**定时任务：**

```text
BackgroundScheduler 每分钟
→ SchedulerRunner.tick()/startup_catch_up()
→ ScheduleStore.due()
→ SchedulerRunner.fire()
→ AgentTaskExecutor 或 RecipeExecutor
→ Agent.run_task()
→ AgentRuntime
→ finish_run() 写状态、输出、错误、证据和耗时
→ schedule_notify 事件
```

### 4.6 关闭

完整应用的 `Butler._handle_exit()`（`butler/butler_app.py:1121`）停止语音、逆序关闭容器服务、停止技能文件监控、sysutil worker 和 Runner。轻量运行时的 `ButlerRuntime.stop()` 停止 `BackgroundScheduler` 并更新生命周期；BHL 的进程级 Hub 另通过 `atexit` 停止 worker。

---

## 5. Agent 核心运行时

### 5.1 核心类及关系

| 类/函数 | 位置 | 职责 |
| --- | --- | --- |
| `AgentRuntime` | `butler/core/agent_runtime/agent_runtime.py:160` | UI 无关的 LLM—工具循环，是原生 Agent 的核心 |
| `AgentConfig` | 同文件 `:68` | 轮次、预算、并行度、检查点、压缩重试、模型和回调配置 |
| `ConversationState` | `types.py:240` | 唯一可变的对话状态；追加/替换消息、token 粗估、序列化 |
| `Message` / `ToolCall` / `ToolResult` / `Event` | `types.py` | 不可变数据模型，兼容 OpenAI 消息格式 |
| `EventStream` | `event_stream.py:44` | 有界追加事件日志、订阅、JSON 保存/加载和重放 |
| `ToolRegistry` | `tool_registry.py:120` | 注册工具、导出 function-calling schema、参数必需项检查和执行 |
| `PermissionSystem` | `permission.py:206` | 权限模式、allow/deny 规则和自动分类 |
| `ContextManager` | `context_manager.py:47` | 按 token 预算执行四阶段上下文压缩 |
| `ButlerAgentBridge` | `butler_adapter.py:57` | 把完整 Butler 服务适配成 AgentRuntime 组件 |
| `Agent` | `butler/agent/agent.py:103` | 数字员工门面；组装运行时、记忆、任务表和结果报告 |

### 5.2 主循环 `AgentRuntime.run()`

`run()` 位于 `agent_runtime.py:268-498`，过程为：

1. 清空取消标记和本轮 token 用量，必要时从 checkpoint 恢复；
2. 创建 `ConversationState`，注入系统提示和用户消息；
3. 有 `session_id` 或启用 checkpoint 时建立会话标识；
4. 可选 `Planner` 先把复杂目标转成计划；
5. 每轮先检查上下文压缩，再经 `_call_llm_with_recovery()` 调用模型；
6. 记录 assistant 消息、事件、token 与成本；
7. 若无 `tool_calls`，根据 `stop_reason` 结束；即使提供商返回 `finish_reason=stop`，只要存在工具调用仍继续执行；
8. 对工具做权限检查，安全工具可并行，写操作串行；
9. 将 `ToolResult` 作为 `role=tool` 消息回灌；失败时追加自愈提示，让模型更换策略；
10. 可选 `Reflector` 判断继续、修正或完成；
11. 保存 checkpoint，直到结束、取消、超预算、报错或达到最大轮数。

返回字典包含：

```json
{
  "response": "最终文本",
  "stop_reason": "end_turn | max_turns | length | error | user_interrupt | permission_denied | budget_exceeded",
  "turns": 3,
  "session_id": "可选会话 ID",
  "events": ["Event 对象列表"],
  "usage": {"total_tokens": 0, "cost": 0}
}
```

### 5.3 模型提供商抽象

`butler/core/llm_providers.py` 提供：

- `LLMConfig`：统一 `provider/endpoint/model/api_key`，并生成 `/chat/completions` URL；
- `resolve_llm_config()`：读取 `AI_PROVIDER`、`API_BASE_URL`、`MODEL_NAME` 和对应 Key；
- `chat_completions_detailed()`：用 `requests` 调用 OpenAI 兼容接口，归一化工具调用与 usage；
- `chat_completions()`：只返回文本、工具调用、停止原因和总 token 的简化接口。

内置提供商包括 DeepSeek、OpenAI、智谱、Anthropic、Gemini、DashScope、千帆和 Ollama。Ollama 默认使用 `http://localhost:11434/v1` 且无需 Key；其他 OpenAI 兼容本地服务可通过 `custom` 或覆盖 base URL 接入。这里使用的是 HTTP 兼容协议，并不要求每家官方 SDK。

### 5.4 工具系统

`register_builtin_tools()`（`builtin_tools.py:67`）注册：

| 工具组 | 代表工具 | 关键行为 |
| --- | --- | --- |
| 文件读取 | `read`、`glob`、`grep`、`ls` | 只读、通常允许并发 |
| 文件修改 | `write`、`edit`、`multi_edit`、`delete`、`move`、`copy` | 写前记录 checkpoint；文本修改返回紧凑 diff |
| Shell | `bash` | `PersistentShell` 维持会话；受权限与策略约束 |
| 记忆 | `memory_search`、`memory_get`、`memory_write` | 使用统一 `MemoryService` |
| 定时任务 | `schedule_create/list/get/update/control/run_now/runs/state` | 与 Web/REST 共用 cron 领域层 |
| 浏览器 | `browser` | Playwright；定时任务可叠加域名、只读和花费策略 |
| Agent Pro | `checkpoint`、`todo` | 查看 diff、整轮回撤和任务清单 |
| 原生模块 | `native_call`、`native_status` | 由 `native_tools.py` 另行注册 |
| 技能/能力 | 动态工具名 | 来自 SkillManager 和 CapabilityRegistry |
| 外部协议 | `mcp_<server>_<tool>`、`task` | MCP stdio 与子代理委托 |

`ToolRegistry.get_schemas()` 生成 OpenAI 兼容 schema；`execute()` 校验 `required` 字段、调用 `ToolExecutor` 并记录命令。路径工具经 `_safe_path()` 限制在 workspace 内，另允许系统临时目录。

### 5.5 权限、预算和可恢复性

- **权限**：`PermissionMode` 包含 `default`、`accept_edits`、`auto`、`bypass_permissions`、`plan`、`dont_ask`。工具还声明 `ALWAYS_ALLOW/REQUIRE_CONFIRM/NEVER_ALLOW`、只读、破坏性和并发安全标记。
- **危险命令**：完整应用和数字员工适配层都额外拦截 `rm -rf /`、`mkfs`、`dd if=`、`shutdown` 等模式，即使自动确认开启也不放行。
- **预算**：`TokenUsage` 归一化输入、输出、缓存和推理 token；`PriceBook` 按模型和缓存/时段/阶梯定价。`agent.max_tokens` 与 `agent.max_cost` 到顶后停止。
- **账本**：每次模型调用写入 `data/usage/ledger.db`；账本失败不会中断对话。
- **检查点**：`CheckpointStore` 在写前保存 blob，在 SQLite 记录 session/turn/path/before/after；支持 `diff()`、`turns()` 和按会话 `rewind()`。
- **会话续跑**：`AgentRuntime.save_state()/load_state()` 处理对话状态；`Agent.run_task()` 在指定 session 或 resume 时默认使用 `data/agent_sessions`。

### 5.6 上下文与事件

`ContextManager` 的四阶段为：

1. `MICRO`：去空消息、去重复系统消息、截断超长工具输出；
2. `AUTO`：达到 `token_limit × compaction_threshold` 后，用 `BudgetCondenser` 压缩；
3. `REACTIVE`：模型报 context too long 后，按约 50% 预算重试；
4. `COLLAPSE`：只保留系统消息、Context Card 和当前用户任务。

完整应用通过 `on_before_compaction` 先把近期要点写入每日记忆，再在压缩后重载 `MEMORY.md`。`EventStream` 默认保留最近 10000 个事件，是 Web 步骤、工具错误和停止原因的共同事实来源；它本身不是自动持久化数据库，需显式保存或接 checkpoint/UI 存储。

### 5.7 子代理与 MCP

`SubagentManager` 使用 Markdown + YAML frontmatter 定义子代理，支持工具白/黑名单、独立模型、轮次、团队、权限模式和受控嵌套。默认子代理没有 `task` 工具，因此不能继续嵌套；显式 `allow_nesting: true` 时才开放，硬上限为 5 层。

定义来源包括内置 `core/agent_runtime/subagents/`、用户级和项目级 `.butler/agents`、`.claude/agents`，以及插件包 `agents/`。`delegate_many` 可并行执行，父代理只接收子代理最终摘要。

MCP 配置位于 `config.yaml` 的 `mcp.servers`，每项含 `name/command/args/env`；`mcp_stdio.py` 启动 stdio server，并将工具注册为 `mcp_<server>_<tool>`。

---

## 6. 技能、核心能力与旧意图系统

### 6.1 SkillManager

`SkillManager`（`butler/core/skill_manager.py:114`）管理技能发现、热加载、工具导出和执行。

**发现与加载：**

1. `resolve_roots()` 解析原生和外部技能根；原生 `skills/` 支持递归分类，外部 dsh/Claude 根主要发现直接子项；
2. `load_skills()` 扫描目录、扁平 `.md` 和 ZIP，同名技能按根优先级 first-wins；
3. `_discover_skill()` 依次读取 `SKILL.md`、`config.yaml`、旧 `manifest.json`；
4. 元数据至少规范出 `provides`、`requires`、`risk`、模型/用户可调用性；
5. 探测二进制、Python 和前端入口；核心插件可立即加载，其余按需装载；
6. `watchdog` 的 `SkillEventHandler` 监听新增、修改、删除并热加载/卸载。

**模型接入：**`export_openai_tools()` 将启用且允许模型调用的技能导出为 function schema；`skill_tools.py` 再注册到 `ToolRegistry`。`agent.max_skill_tools` 默认限制为 40，避免工具过多挤占上下文。

**执行：**`execute()`（`skill_manager.py:873`）处理风险升级、依赖和 secret 注入，再分派到 Python 子进程、已加载 runtime、二进制或允许脚本。Python 入口还会做 AST 禁忌调用检查，但这不是完整的操作系统沙箱，第三方技能仍需按不可信代码审查。

### 6.2 核心能力注册表

`butler/core/capabilities/registry.py` 用 `CapabilitySpec` 声明核心能力，`builtin.py` 注册 `reading`、`scanner`、`versioning`、`commands`、`dsh`、`documents`、`audio`、`skills_admin`、`media`、`system`、`network` 等。

它与 Skills 的区别：

- 核心能力随系统提供，不依赖技能目录，不应被第三方热替换；
- 同一声明可生成 prompt、工具 schema，并供 CLI/TUI/Web/REST 复用；
- handler 多为薄适配，实际逻辑仍在 `butler/core/` 或 `package/`。

### 6.3 旧意图与扩展系统

`IntentRegistry`（`intent_dispatcher.py:21`）仍用于完整应用的旧循环和显式命令：

- `@register_intent` 注册本地或 LLM 意图；
- `dispatch_by_llm_intent()` 提供 60 次/60 秒速率限制、5 秒超时、连续 5 次失败熔断、30 秒半开恢复和指标；
- `match_intent_locally()` 使用文本余弦相似度做本地匹配。

`ExtensionManager`、`LocalNLU`、`HybridRouter` 和 `SkillManager.match_skill()` 也承担不同历史阶段的匹配/执行职责。新开发应优先进入原生工具/核心能力/Skill 链路，不要继续扩张旧意图分支。

### 6.4 旧式 PackageLoader

`butler/package_runtime/loader.py` 是另一套包机制：包安装到 `butler/data/installed_packages/`，以 `manifest.json` 描述，入口必须实现 `run(input_data=None, **kwargs)`，注册状态存 SQLite。轻量运行时的 YAML `WorkflowEngine` 通过它执行步骤。

它不是 `skills/` 的同义词，也不是 `pyproject.toml` 的 Python 包发布机制。当前冷启动会创建演示包，因此评估生产行为时应区分演示数据与真实技能。

---

## 7. 记忆系统

### 7.1 为什么代码中有多个记忆类

当前版本存在不同职责和历史层级的实现，不能只看类名都称为“长期记忆”：

| 实现 | 主要消费者 | 数据与职责 |
| --- | --- | --- |
| `MemoryService` | 原生记忆工具、启动注入、Dream、Go 检索回退 | `MEMORY.md`、每日日志、归档、FTS5 索引，是文件记忆与检索的权威服务 |
| `UnifiedMemoryEngine` | 完整 `Butler` 应用 | 组合事实数据库 `AbstractLongMemory` 与 `HybridMemoryManager` 日志系统 |
| `AgentMemory` | `butler.agent.Agent`、Web 记忆页、定时任务 | 结构化任务经验 `agent_experiences`，并同步经验摘要到 `MEMORY.md` |
| `butler.memory.MemoryManager` | 轻量 `ButlerRuntime` | 包装 `ShortTermMemory` 和 `LongTermMemory` 的兼容门户；不是 AgentRuntime 主循环本身 |

### 7.2 MemoryService：Markdown + FTS5

`MemoryService`（`core/memory/service.py:159`）的关键方法：

| 方法 | 行为 |
| --- | --- |
| `daily_append()` | 向当天日志追加原始内容，并增量更新索引 |
| `remember()` | 写入整理层；支持去重、可选稳定 key、同键新值作废旧值 |
| `supersede()` | 保留历史行，但标记不再生效 |
| `consolidate()` | 合并 Dream 产生的多条知识并写 `DREAMS.md` 审计 |
| `bootstrap()/bootstrap_block()` | 读取仍生效的记忆，按行数/字节限制注入系统提示 |
| `search()` | 优先 SQLite FTS5，失败时扫描文件打分 |
| `ensure_index()` | 依据文件指纹增量重建变化文件 |
| `get()` | 在记忆 root 内按行读取，阻止路径穿越 |

检索会生成 ASCII 词和中文二元组 token。FTS5 不可用、损坏或无结果时可退回线性扫描，因此基本检索不依赖 Redis、Zvec、Go 或云端 embedding。

### 7.3 UnifiedMemoryEngine：事实库与日志双轨

完整应用的 `_initialize_long_memory()` 实际顺序是：

```text
有 DeepSeek 兼容 API key
  ├─ 尝试 RedisLongMemory（还要求 redis/redisvl 和可用 Redis）
  └─ 失败后尝试 ZvecLongMemory（还要求 zvec）
无可用后端或初始化失败
  └─ SQLiteLongMemory
最终统一包装为 UnifiedMemoryEngine(backend, hybrid_memory_manager)
```

注意：这不是无条件依次探测所有后端。当前代码只有在取得 API key 时才尝试 Redis/Zvec；无 key 直接落到 SQLite。

- `SQLiteLongMemory` 使用 `data/butler_memory/long_memory.db`，有 FTS5 触发器、中文二元组 LIKE 回退和最近历史；
- `RedisLongMemory` 用 embedding + RedisVL 向量检索；
- `ZvecLongMemory` 使用本地 `zvec_memory/`；
- `HybridMemoryManager` 追加每日 Markdown，并优先调用 Go `hybrid_memory`，空结果/异常时用同一 `MemoryService`；
- `UnifiedMemoryEngine.record_interaction()` 同时写日志和事实库，并仅对 SQLite 的聊天响应保留最近 200 条，避免闲聊无限灌满事实库。

### 7.4 AgentMemory：任务经验

`AgentMemory`（`core/agent_memory.py:33`）把任务、总结、工具、状态和时间写入 `agent_experiences` 表。`recall()` 以关键词重叠召回相似经验，`format_for_prompt()` 在下次任务前生成系统消息；`remember()` 同时把短摘要交给 `MemoryService` 写入 `MEMORY.md`。

`Agent` 默认把自身 `db_path` 传给 `AgentMemory`。阅读数据时需注意 `butler/agent/agent.py:120-125` 的默认任务库路径仍指向 `butler/data/system_data/long_memory.db`，而独立构造 `AgentMemory()` 的默认路径是根目录 `data/butler_memory/long_memory.db`。

### 7.5 记忆生命周期

```text
会话开始：MemoryService.bootstrap / AgentMemory.recall
       ↓
任务执行：工具结果进入 ConversationState 和 EventStream
       ↓
需要回忆：memory_search / memory_get / UnifiedMemoryEngine.search
       ↓
学到事实：memory_write / AgentMemory.remember / UnifiedMemoryEngine.save_fact
       ↓
上下文将压缩：近期要点 flush 到每日日志
       ↓
Dream：读取近 3 天日志 → LLM 提炼 → 去重/归档 → DREAMS.md 审计
```

---

## 8. 定时任务、Dream 与自治服务

### 8.1 定时任务领域模型

| 组件 | 位置 | 职责 |
| --- | --- | --- |
| `Schedule` | `core/cron/schedule.py` | 一次、间隔、每日、工作日、每周、每月和五段 Cron 的解析与下次时间计算 |
| `ScheduledTask` / `RunRecord` | `core/cron/store.py` | 任务定义与单次运行记录的数据模型 |
| `ScheduleStore` | 同文件 `:231` | SQLite CRUD、软删除、到期查询、运行记录、recipe 和跨次 state |
| `SchedulerRunner` | `core/cron/runner.py:76` | 到期扫描、补跑、繁忙会话延后、执行、通知、下次时间 |
| `AgentTaskExecutor` | `core/cron/agent_executor.py:77` | 真正创建 Agent 并运行一轮，映射完成/失败/超时/需确认 |
| `RecipeExecutor` | `core/cron/recipe.py` | 已固化且校验通过的浏览器步骤可不调模型直接重放 |
| `schedule_api` | `core/schedule_api.py` | Web/REST 统一动作和 TS 契约字段来源 |

数据库默认是 `data/scheduled_tasks.db`，包含：

- `schedule_tasks`：计划、时区、会话模式、工作目录、通知和执行策略；
- `schedule_runs`：状态、触发来源、起止时间、输出、错误和证据；
- `schedule_recipes`：固定步骤及预期校验；
- `schedule_state`：每个任务跨运行保存的键值状态。

运行模式为 `continue`（续已有会话）、`new`（每次新会话）和 `standalone`（独立任务）。核心规则是“离线错过只补一次”“绑定会话忙时延后”“运行结果只信记录”。超时默认 1800 秒；Python 无法强杀线程，因此超时语义是请求取消并把记录标记为 timeout，而不是宣称线程已消失。

### 8.2 DreamEngine

`DreamEngine`（`core/dream_engine.py:12`）包含两条相对独立的流程：

1. **记忆整合**：受电池/资源策略和 24 小时冷却约束，读取近 3 天日志；完整应用有 NLUService 时用 LLM 提炼，再由 `MemoryService.consolidate()` 去重、归档和审计；
2. **Dream-RSI**：有 discovery forest 历史时，通过 `DreamOrchestrator.dream_phase()` 回放旧探索、比较候选策略并保存更优策略；没有历史则跳过。

`DreamOrchestrator`（`core/dream/orchestrator.py:70`）还可执行在线 rollout：`plan_grid` → 并行 `attempt_fn` → 构建发现树 → 离线 Dreamer 评估/修订 → 重部署策略。它只更新探索策略，不替换底层 Agent 或评估器。默认状态为 `data/dream/forest.json` 和 `data/dream/policy.json`。

### 8.3 自愈、主动代理与后台资源

- `SelfHealing.analyze_failure()`：先用正则规则处理网络超时、429、缺依赖、权限、文件不存在、语法和 OOM；未命中再让 LLM 返回 `retry/fallback/ignore/abort` 策略。原生 AgentRuntime 的默认“自愈”主要是把失败观察回灌给模型，完整旧循环还会调用该服务。
- `ProactiveAgent.tick()`：后台资源允许且用户空闲超过 2 小时后，低频率执行健康检查、日志回顾或改进建议。
- `CronScheduler`：完整应用内部的轻量周期触发器，负责 Dream、主动代理、TimeMachine 等，不应与持久化 `SchedulerRunner` 混淆。
- `BackgroundScheduler`：轻量运行时的线程循环，负责心跳、Dream 和持久化定时任务 tick。
- `AutonomousSwitch` / `HealthMonitor` / `DynamicResourceManager`：进程治理、健康检查和资源降载，主要属于完整应用或通用包层。

### 8.4 事件、消息与工作流

| 组件 | 传输/存储 | 用途 |
| --- | --- | --- |
| `EventBus` | 进程内 pub/sub；同步或 4 线程异步 | UI 输出、语音状态、cron、workflow、通知等 |
| `MessageBus` | `data/team/inbox/<recipient>.jsonl` | 多智能体持久化消息；读取即消费并清空收件箱 |
| 完整 `WorkflowEngine` | `butler/core/workflow_engine.py` | DAG 步骤、依赖与事件执行 |
| 轻量 `WorkflowEngine` | `butler/workflow/engine.py` | 顺序 YAML 工作流，调用 PackageLoader/Executor |
| `TimeMachine` | `data/system_data/time_machine.db` | 系统状态快照、区间查询和过期清理 |

---

## 9. BHL 混合语言链路

### 9.1 组件职责

| 组件 | 职责 |
| --- | --- |
| `HybridHub` | 扫描 manifest、构建、建立方法索引、选择模块、懒启动、重试和统一结果信封 |
| `HybridLinkClient` | 管理单个 worker 子进程；stdin/stdout JSON-RPC；请求 ID 配对、事件回调、超时和停止 |
| `hybrid_fallbacks.dispatch_fallback()` | 对已实现的 Python 回退方法进行分派 |
| `native_tools.py` | 向 Agent 暴露 `native_call` 和 `native_status` |
| `programs/*/manifest.json` | 声明语言、源码、构建命令、可执行文件/运行时、协议和方法 |

`HybridRouter` 名称虽相似，但它是技能的正则/语义路由器，不属于 BHL 进程通信链。

### 9.2 调用流程

```mermaid
sequenceDiagram
    participant A as Agent/CLI/Python
    participant H as HybridHub
    participant C as HybridLinkClient
    participant W as Native worker
    participant F as Python fallback

    A->>H: call(method, params, module?)
    H->>H: discover/method_index，选择候选
    H->>C: _ensure_worker() 懒启动
    C->>W: 单行 JSON-RPC request
    W-->>C: 同 id 的 JSON-RPC response
    C-->>H: result 或 error
    alt 原生调用成功
        H-->>A: {ok:true, via:"native:<lang>", result}
    else 无可用候选/启动或调用失败
        H->>F: dispatch_fallback(method, params)
        F-->>H: result 或 unsupported
        H-->>A: {ok:true, via:"fallback"} 或 {ok:false,error}
    end
```

- `discover()` 只接受有语言和可执行文件声明的 manifest；
- `build()` 使用 gcc/g++/go/cargo，缺工具链时跳过；解释型模块无需编译，但要求 runtime 在 PATH；
- `method_index()` 对同名方法按“已构建优先、名称排序”；
- `call()` 可显式指定 module；原生错误会尝试下一个候选，超时/进程死亡会清理 worker；
- `protocol="cli"` 支持一次性命令，通过方法级 `argv` 模板传参，stdout/stderr 进入结果；
- 进程退出时 `get_hub()` 注册的全局 Hub 会停止所有 worker。

### 9.3 协议与结果

请求为单行 JSON-RPC 2.0，当前客户端还附加 `priority`：

```json
{"jsonrpc":"2.0","method":"factorize","params":{"number":91},"id":"uuid","priority":5}
```

无 `id` 的消息被当作异步事件。Hub 对上层统一返回：

```json
{
  "ok": true,
  "method": "factorize",
  "module": "hybrid_compute",
  "language": "cpp",
  "via": "native:cpp",
  "result": {"factors": [7, 13], "count": 2},
  "elapsed_ms": 2.1
}
```

`via` 是判断是否真正执行原生代码的关键；Python 回退为 `fallback`，失败为 `none`。

### 9.4 当前 manifest 模块

自动能力清单在该快照列出 21 个混合模块：

| 模块 | 语言/形态 | 代表方法或职责 |
| --- | --- | --- |
| `hybrid_sysutil` | C worker | 系统信息、进程、搜索、patch、显示与连接检查 |
| `word_counter`（目录 `c_word_counter`） | C CLI | `count_words` |
| `hybrid_compute` | C++ worker | `factorize`、`fibonacci` |
| `hybrid_math` | C++ worker | `get_stats`、`matrix_test` |
| `hybrid_doc_processor` | C++ worker | `analyze_file` |
| `hybrid_vision` | C++ worker | `process_test` |
| `hybrid_archive` | C++ CLI | `stream_replace` |
| `hybrid_memory` | Go worker | `search`、`get_stats` |
| `hybrid_net` | Go worker | 网络检查、端口扫描、ping、benchmark、下载 |
| `hybrid_system_executor` | Go worker | 审计、日志扫描、节点发现、远程分派 |
| `hybrid_memos` | Go worker | 备忘录 CRUD/搜索 |
| `hybrid_crypto` | Rust worker | SHA-256、文件哈希、加密/解密 |
| `hbl_echo` | JavaScript/Node | `echo`、`upper` |
| `hbl_math` | TypeScript/Node | 计算与 greet 示例 |
| `hbl_shell` | Shell | `whoami`、`date` |
| `bcli` | C/专用串口 | STM32 控制，不是普通 stdio 路由方法 |
| `ble_framework` | C++ | 蓝牙框架模块 |
| `butler_runner` | Go | 远程 Runner 节点程序 |
| `hybrid_terminal` | Go | 高性能终端 |
| `hybrid_ts_tool` | TypeScript | TS 工具示例 |
| `MarkItDown转换器` | Python | 文档转换 GUI/模块 |

详细协议见 `docs/bhl.md` 和 `docs/HYBRID_LINK_SPEC.md`。

### 9.5 回退的真实范围

回退不是“所有方法都有等价 Python 实现”。`dispatch_fallback()` 当前覆盖 `search`、数学、部分网络、哈希、系统信息、进程、文件搜索、审计、日志扫描、节点发现和统计等；`hash_file`、文件加解密、备忘录 CRUD、部分 C 系统操作等没有通用回退。无原生模块且无回退时，Hub 会返回失败，而不是伪造成功。

---

## 10. API、Runner 与用户界面

### 10.1 FastAPI 网关

`butler/core/api.py` 定义核心 `app`：

| 路由/机制 | 鉴权 | 用途 |
| --- | --- | --- |
| `GET /healthz` | 无 | 进程存活探针 |
| `GET /readyz` | 无 | SecretVault、NLU、Runner、意图熔断器等依赖状态，可返回 degraded |
| `GET /health` | 无 | 简单网关健康信息 |
| `POST /sensor/data` | Bearer | 传感器数据进入 SensingAPI |
| `POST /api/features/{module}/{action}` | Bearer | UI、schedule、git、session、project、worktree、computer、reading、scanner、version、cmd、dsh 的统一入口 |
| `GET /api/e2e/info` | Bearer | E2E 算法、TTL 和 key id |
| `POST /api/e2e/exec/{module}/{action}` | Bearer + 加密信封 | 与 features 共用分派，但请求/响应使用 AES-256-GCM |
| `/ui/app/` | 静态页面；API 仍需令牌 | 主面板 |
| `/ui/schedule` | 静态页面；API 仍需令牌 | 定时任务控制台 |
| `/` | 无 | 重定向到 `/ui/app/` |

中间件提供 CORS、安全响应头和基于 Content-Length 的请求体大小限制。默认 host 为 `127.0.0.1`、port 为 `5001`、`use_ssl=true`；未提供证书时尝试生成自签名证书，失败才回退 HTTP。

轻量运行时的外层 FastAPI 另有 `GET /api/health`、`POST /api/task`、`GET /api/packages`、`GET /api/tasks` 和 `/api/e2e/task`，随后把核心 API 挂到 `/`。完整应用直接使用核心 API，不应假设这些外层路由在每种模式下都存在。

### 10.2 API Token

核心 API 的 token 读取顺序由 `api_token.py` 统一为：

```text
SecretVault(rest_api_bearer_token)
→ BUTLER_API_TOKEN
→ data/api_token（写入时 chmod 0600）
```

`butler open` 会确保 token 存在，把完整 URL 的令牌放在 fragment `#t=` 中；fragment 不随 HTTP 请求发送，前端读取后写入 localStorage 并清理地址栏片段。轻量运行时的外层 `/api/task` 还有自己的环境变量/临时 token 逻辑，因此生产部署应显式统一设置 `BUTLER_API_TOKEN`，避免不同入口使用不同凭据。

### 10.3 Runner WebSocket

`RunnerServer`（`core/runner_server.py:50`）用于管理 Go Runner 节点：

- 默认 `127.0.0.1:8000`，完整应用启动；
- token 至少 16 字符且不能是已知弱值；
- 业务消息用 HMAC-SHA256 签名，并有每秒滑动窗口限流；
- 注册后保存 `RunnerInfo`（ID、IP、环境、连接和最后活跃时间）；
- 心跳监控每 15 秒检查，默认 60 秒无活动断开；
- 支持请求 ID 配对、同步/异步命令和指标广播；
- 可启用 WSS；E2E 开启时只接受 `{"type":"enc","e2e":...}`，拒绝明文降级。

Runner 与 REST API 是不同协议、不同端口、不同 token 配置项。

### 10.4 TUI、经典 GUI 与 Web 面板

- `ButlerTUI` 是大型 Textual 应用，包含对话、工具、记忆、任务、技能、包、Agent、TimeMachine 和设置视图；`run_tui()` 尝试连接完整 Butler，失败时保留演示界面。
- `butler gui` 进入 `butler_app_enhanced.py` 的经典桌面路径。
- Web 主面板位于 `web/apps/butler-ui`，页面包括今日、对话、活动、记忆、账单、软件、设置和定时任务；所有数据通过统一 features API。
- Web 对话不是同步 HTTP 长请求，而是 `ChatJob` 后台线程 + 轮询。 job 状态在进程内保存，最多保留 30 个；文件改动、审批、任务经验和账本分别由各自持久化模块保存。

### 10.5 Web 契约与构建

```text
butler/core/api.py + butler/core/schedule_api.py
→ python3 scripts/export_web_contract.py
→ web/contract.json
→ pnpm gen
→ web/packages/butler-client/src/generated.ts
→ pnpm typecheck / pnpm build
→ butler/core/system/ui_app 与 schedule_ui
→ FastAPI StaticFiles 托管
```

`web/packages/butler-client` 只依赖 fetch，封装 schedule API；两个应用使用原生 TypeScript/DOM。构建脚本用 Bun 输出 `index.html/styles.css/app.js`，并拒绝内联脚本或内联样式，以符合网关 `default-src 'self'` CSP。构建产物随仓库提供，普通 Python 用户不需要 Node。

### 10.6 翻译扩展

`frontend/translate` 是独立的 MV3 扩展，不是 `web/` 主面板的一部分：

- `content.ts` 负责段落发现、懒加载、SPA 增量和双语 DOM；
- `background.ts` 负责 WebSocket/RPC、快捷键和右键菜单；
- 后端是 `package.document.translate_system`，提供缓存、术语表、翻译记忆、上下文和多个 provider；
- 默认连接 `ws://127.0.0.1:8765`；
- `tsc` 直接生成 classic scripts，`dist/` 随仓库提交，无打包器运行时依赖。

---

## 11. 通用包与内置业务模块

### 11.1 `package/` 通用包

| 目录 | 职责 | 代表类/模块 |
| --- | --- | --- |
| `core_utils/` | 配置、日志、依赖、嵌入、配额、知识库、进程与健康、线程和混合编排 | `ConfigLoader`、`LogManager`、`QuotaManager`、`AutonomousSwitch`、`HealthMonitor` |
| `document/` | Office/PDF/Markdown 转换、文档解释、Excel、扫描、翻译和跨目录分析 | `DocumentInterpreter`、`OfficeAutomator`、`MarkerTool`、`TranslationSystem` |
| `document/translate_system/` | 翻译 provider、缓存、术语、TM、OCR、历史、文档导出与 BHP 服务 | `TranslationSystem`、`TranslationCache`、`Glossary`、`TranslationMemory` |
| `file_system/` | 文件管理、归档、迁移、整理、回收和路径守卫 | `FileManager`、`SmartMigrationEngine`、`DataRecycler`、`FileSystemGuard` |
| `network/` | 爬虫、邮件、天气、图搜、云存储和 Go 网络工具适配 | `ButlerCrawler`、`EmailAssistant`、`CloudStorageManager` |
| `security/` | 对称/非对称加密、账号、权限、隔离和 NetGuard 子系统 | `DualLayerEncryptor`、`AccountManager`、`Sandbox` |
| `security/netguard/` | 独立 FastAPI 网络安全应用，含模型、路由、服务、存储和外部威胁情报 | `ScanService`、`TrafficService`、`ThreatIntelService` |
| `device/` | OS 操作、STM32、BLE、红外、终端、ADB 和独立设备管理 | `STM32HardwareBridge`、`BLEConnector`、`StandaloneManager` |
| `vision/` | 图片、二维码与文字识别 | `PictureRecognition`、`Word_reading`、`QR-Code-Recognition` |
| `algorithm/` | 通用算法、数学工具和模块路径优化 | `ModulePathOptimizer` |
| `storage_hub/` | 旧/通用存储驱动抽象和 SQL migrations | `StorageHub`、`LocalDriver`、`AWSDriver`、`AliyunDriver` |
| `media/`、`custom_tools/` | 音乐与定制工具兼容入口 | `music.py` 等 |

NetGuard 是较独立的子应用，依赖面比 Butler 默认运行时更大；不能因它位于 `package/` 就假设主程序启动会加载其全部 Web 服务。

### 11.2 `butler/core/` 内置业务域

| 域 | 内容 |
| --- | --- |
| `documents/` | PDF、DOCX、XLSX 重算、MarkItDown 和格式转换 |
| `reading/`、`audio/`、`voice_service.py` | 文件/网页朗读、角色解析、Edge TTS、字幕、语音采集与多引擎 STT/TTS |
| `media/` | 媒体扫描、视频库、mpv/VLC/ffplay/系统播放器适配、截屏/录屏和压缩 |
| `system/archive_manager/` | 压缩包列表、预览、提取、压缩和同步 |
| `system/geek_uninstaller/` | 软件枚举、严格匹配、路径守卫、残留清理、隔离区、注册表备份和系统监控 |
| `system/storage_hub/` | WebDAV/OneDrive/百度适配、缓存、桥接和 Hub 管理 |
| `system/security/` | Web/API/云/LLM/移动/SDLC 安全测试编排 |
| `network/` | Aria2 下载、云挂载、媒体嗅探、下载器和链路分档 |
| `remote/`、`hal/`、`agent_node.py`、`cluster_manager.py` | 手机控制桥、硬件抽象、gRPC 节点和集群发现 |
| `version_store.py`、`artifact_store.py` | 单文件版本、artifact 元数据和生成物保存 |

这些模块大量采用延迟导入和可选依赖，缺失语音、视觉、硬件或外部播放器时不应拖垮纯文本 Agent。

---

## 12. 配置与数据持久化

### 12.1 配置加载

当前主要有两个配置接口：

| 接口 | 用途 | 来源与优先级 |
| --- | --- | --- |
| `package.core_utils.config_loader.ConfigLoader` | 完整应用、API、Agent 的主要读取入口 | 优先 `config/config.yaml`，不存在才读 `config/system_config.json`；做 `${VAR}` 替换后用 `ButlerConfig` 校验；`get()` 在配置值为 None 时回退环境变量 |
| `butler.core.config_manager.ConfigManager` | 交互式配置、模型采样参数和 UI 设置等 | 加载 YAML，再把 `.env` 中已识别的 AI/语音字段映射进缓存；写 AI 配置到 `.env`，其他配置写 YAML |

`ButlerConfig`（`config_model.py:340`）组合 API、Agent、MCP、语音、显示、性能、解释器、Runner、网关、朗读、扫描、版本、dsh 和命令配置。`load_config_from_env()` 还提供环境变量到强类型配置的显式构造方式。

**维护建议：**新代码应沿用统一的强类型字段，不要继续增加只被某一个加载器识别的私有配置键。`config/settings.yaml` 是早期配置样例，当前 `constants.SYSTEM_CONFIG_YAML` 指向的是 `config/config.yaml`。

### 12.2 主要配置项

| 配置 | 默认值/示例 | 影响 |
| --- | --- | --- |
| `AI_PROVIDER` | `deepseek` | 模型提供商；可选 openai/zhipu/anthropic/gemini/dashscope/qianfan/ollama/custom |
| `DEEPSEEK_API_KEY` 等 | 用户填写 | 云端模型鉴权；Ollama 可无 Key |
| `API_BASE_URL` / `MODEL_NAME` | 覆盖 provider 默认 | 本地模型或兼容代理 |
| `agent.runtime` | `true` | 完整应用优先原生 AgentRuntime |
| `agent.max_turns` | 25 | 单任务最大轮次 |
| `agent.permission_mode` | `default` | 工具权限策略 |
| `agent.auto_confirm` | `true` | 无 UI 时非只读工具自动确认；高危命令仍拒绝 |
| `agent.max_skill_tools` | 40 | 暴露给模型的技能工具上限 |
| `agent.memory` / `memory_limit` | `true` / 3 | 任务经验开关与召回数量 |
| `agent.max_tokens` / `max_cost` | 0 / 0 | 0 表示不限，否则形成任务预算 |
| `agent.scheduler_autostart` | `false` | 完整应用是否自动启动主动代理调度器 |
| `api_gateway.*` | `127.0.0.1:5001`、TLS/E2E 开 | REST 监听、安全、CORS 和 body 限制 |
| `runner_server.*` | `127.0.0.1:8000`、TLS/E2E 开 | Runner 监听与消息安全 |
| `mcp.servers` | `[]` | MCP stdio server 列表 |
| `ui.confirm_enabled` | `true` | Web 对话非只读工具进入人工审批 |

### 12.3 数据地图

| 路径 | 内容 | 主要写入者 |
| --- | --- | --- |
| `data/butler_memory/MEMORY.md` | 持久事实、偏好、决定和任务经验摘要 | `MemoryService`、`AgentMemory`、Dream |
| `data/butler_memory/memory/YYYY-MM-DD.md` | 只追加每日原始日志 | `MemoryService`、`HybridMemoryManager` |
| `data/butler_memory/memory/archive/` | 超预算的整条旧记忆 | `MemoryService` |
| `data/butler_memory/DREAMS.md` | 记忆整合/作废审计 | `MemoryService` |
| `data/butler_memory/long_memory.db` | SQLite 事实库、FTS、迁移及可能的任务经验 | `SQLiteLongMemory`、`AgentMemory`、migration |
| `data/butler_memory/memory_index.db` | Markdown 日志派生 FTS5 索引，可重建 | `MemoryService` |
| `data/butler_memory/zvec_memory/` | 可选 Zvec 向量数据 | `ZvecLongMemory` |
| `data/scheduled_tasks.db` | 定时任务、运行、recipe、state | `ScheduleStore` |
| `data/checkpoints/checkpoints.db` + `blobs/` | 写前快照和按轮编辑记录 | `CheckpointStore` |
| `data/agent_sessions/` | Agent 对话 checkpoint | `AgentRuntime` |
| `data/usage/ledger.db` | 每次 LLM 调用的 token/成本账本 | `usage_ledger` |
| `data/ui/pending.db` | Web 人工审批和状态 | `ui_confirm` |
| `data/system_data/time_machine.db` | 系统状态快照 | `TimeMachine` |
| `data/system_data/version_store.db` + `version_repo/` | 文件版本元数据和影子仓库存储 | `VersionStore` |
| `data/team/inbox/*.jsonl` | 多智能体收件箱 | `MessageBus` |
| `data/notifications.db` | 通知记录 | notifier 系统 |
| `data/api_token` | 本地 API Bearer token，目标权限 0600 | `butler open` / `api_token` |
| `data/dream/forest.json` / `policy.json` | Dream 发现历史与探索策略 | Dream adapter/orchestrator |
| `logs/` | 运行日志 | `LogManager` 等 |
| `butler/data/installed_packages/` | 旧式 PackageLoader 安装包 | `PackageLoader` |
| `butler/data/system_data/long_memory.db` | `Agent` 未显式传 db_path 时的 tasks/经验库 | `butler.agent.Agent` |

删除数据目录会影响记忆、历史和设置的可恢复性；源码仓库中的示例数据不等于用户运行后可安全随意清理的全部状态。

---

## 13. 依赖关系

### 13.1 内部模块依赖主线

```text
butler_launcher
├─ butler.__main__
│  ├─ butler.tui.main
│  │  └─ butler.butler_app.Butler
│  │     ├─ core.memory.memory_engine
│  │     ├─ core.skill_manager
│  │     ├─ core.agent_runtime.butler_adapter
│  │     │  └─ AgentRuntime + builtin/native/MCP/skill/capability/subagent tools
│  │     ├─ core.runner_server
│  │     ├─ core.api
│  │     └─ package.core_utils / package.device / package.security
│  └─ core.runtime.ButlerRuntime
│     ├─ butler.agent.Agent
│     ├─ butler.memory.MemoryManager
│     ├─ butler.package_runtime.PackageLoader
│     ├─ core.cron
│     └─ core.api
└─ butler_cli
   ├─ butler.cli.*
   ├─ core.skill_manager / capability / document / system
   └─ package.*

core.api
├─ core.ui_api → ui_chat → butler.agent.Agent → AgentRuntime
├─ core.schedule_api → core.cron → butler.agent.Agent
├─ core.capabilities / package.document / package.security
└─ core.api_token / secret_vault / e2e_crypto

AgentRuntime tools
├─ builtin tools → workspace、memory、cron、browser、checkpoint
├─ skill tools → SkillManager → skills + package
├─ native tools → HybridHub → programs + Python fallback
└─ capability tools → CapabilityRegistry → core + package
```

### 13.2 外部 Python 依赖策略

`pyproject.toml` 声明 Python `>=3.10`，默认安装包含核心、Office、LLM、Textual/Rich 等依赖；可选 extras 包括：

| Extra | 用途 |
| --- | --- |
| `audio` | 本地/在线语音、录音和播放 |
| `vision` / `scan-ocr` | OpenCV、Tesseract、截图和 PaddleOCR |
| `office` | Word、Excel、PowerPoint、PDF、EPUB、RTF 和 ReportLab |
| `llm` | OpenAI、Anthropic、DeepSeek、Instructor SDK |
| `browser` | Playwright |
| `crawler` | Scrapy、Selenium 等 |
| `ml` | NumPy/SciPy/scikit-learn |
| `redis` | Redis/RedisVL |
| `cloud` / `network` / `security` | 云盘、SSH/WebSocket、加密 |
| `all` | 聚合大部分可选依赖 |

`requirements.txt` 是更宽的全量/开发安装清单，还包含 `pydantic`、`zvec`、`pandas`、`pyautogui` 等。两份清单并非机械生成且并不完全一致；变更依赖时应同时检查导入路径、可选降级、Docker构建和 CI 的 `pip install .`。

FastAPI/Uvicorn 在 `ButlerRuntime._start_api_server()` 中有缺失时自动 pip 安装逻辑，但可重复的开发/生产环境最好显式安装并锁定，而不依赖启动时联网修改环境。

### 13.3 系统与外部工具依赖

| 能力 | 外部要求 |
| --- | --- |
| BHL C/C++ | gcc、g++ |
| BHL Go | Go；`hybrid_memos` 还涉及 cgo、SQLite 和模块下载 |
| BHL Rust | cargo/rustc |
| HBL TS/JS/Shell | node、bash 等 manifest 声明的 runtime |
| Web 源码构建 | pnpm、TypeScript、Bun；运行预构建页面不需要 |
| 翻译扩展源码构建 | npm、TypeScript；直接加载已提交 dist 不需要构建 |
| 浏览器自动化 | Playwright 及 Chromium |
| 音频 | PortAudio/PyAudio 或相应系统音频设备；容器需映射 `/dev/snd` |
| OCR/视觉 | Tesseract 或 PaddleOCR、OpenCV；部分功能还需摄像头/显示服务 |
| 媒体播放 | mpv/VLC/ffplay 或系统播放器，按适配器选择 |
| Aria2 下载 | aria2 进程/RPC |
| Redis/Zvec | 对应 Python 包和可用服务/本地库 |
| Docker 本地 Ollama | compose `ollama` profile，容器网络需能访问宿主或服务地址 |

---

## 14. 安装、配置与运行

### 14.1 推荐安装

Linux/macOS：

```bash
curl -fsSL https://raw.githubusercontent.com/HelloEveryboby/Butler/main/scripts/install.sh | bash
```

Windows PowerShell：

```powershell
irm https://raw.githubusercontent.com/HelloEveryboby/Butler/main/scripts/install.ps1 | iex
```

安装器负责隔离环境、依赖和命令注册。完成后新开终端：

```bash
butler init
butler doctor
butler start
```

### 14.2 手动开发安装

```bash
git clone https://github.com/HelloEveryboby/Butler.git
cd Butler
python -m venv venv
source venv/bin/activate              # Windows: venv\Scripts\activate
python -m pip install -r requirements.txt
python -m pip install -e .
python -m pip install fastapi uvicorn  # 显式准备 API 服务，避免首次启动热安装
cp .env.example .env                  # Windows 可手动复制
export PATH="$PWD/bin:$PATH"           # 克隆模式使用 bin/butler
```

最小云端模型配置：

```dotenv
AI_PROVIDER=deepseek
DEEPSEEK_API_KEY=your_real_key
```

本地 Ollama 示例：

```dotenv
AI_PROVIDER=ollama
API_BASE_URL=http://localhost:11434/v1
MODEL_NAME=llama3.1
```

也可用 `butler init` 或 `butler config` 交互配置。不要将真实 `.env`、token、SecretVault 主密码或记忆数据库提交到 Git。

### 14.3 常用运行方式

**终端交互：**

```bash
butler tui
```

**轻量 API + Web 面板：**

```bash
# 终端 1
butler start --host 127.0.0.1 --port 5001

# 终端 2
butler open
# 仅打印地址：butler open --print
```

默认 TLS 开启，地址可能是 `https://127.0.0.1:5001/ui/app/`；自签名证书需要按本机浏览器提示处理。核心健康检查：

```bash
curl -k https://127.0.0.1:5001/healthz
```

**完整无头应用（含 Runner 与完整 KAIROS/HAL 初始化）：**

```bash
butler headless --host 127.0.0.1 --port 5001
```

**独立数字员工任务：**

```bash
butler agent list
butler agent run supervisor "检查项目结构并给出摘要"
```

**纯 AgentRuntime 开发入口：**

```bash
python -m butler.core.agent_runtime.cli "列出当前目录的 Python 文件"
python -m butler.core.agent_runtime.cli --interactive --mode default
```

该入口当前自己的 LLM handler 主要按 DeepSeek 配置构造；需要完整多提供商、技能和子代理接线时，优先使用 `butler agent run` 或正式应用入口。

### 14.4 BHL 使用

```bash
butler hybrid status
butler hybrid build
butler hybrid build hybrid_crypto --force
butler hybrid call factorize --params '{"number":91}'
butler hybrid call hash_sha256 --module hybrid_crypto --params '{"text":"butler"}'
butler hybrid new image_ops --lang cpp
```

构建失败不等于整个 Butler 不可用；有 Python 回退的方法可继续，无回退的方法会明确失败。

### 14.5 Docker

```bash
cp .env.example .env
# 编辑 .env 后：
docker compose up -d --build

# 可选同时启动 Ollama：
docker compose --profile ollama up -d --build
```

- 镜像基于 Python 3.12 slim，多阶段构建并以非 root `butler` 用户运行；
- 默认 CMD 是 `python -m butler.butler_app --headless`，属于完整应用路径；
- 映射 5001、8000、3000，挂载 `data/`、`config/`、`logs/`；
- 容器访问宿主 Ollama 时，按 compose 注释启用 `host.docker.internal` 并配置 base URL；
- 音频设备映射、GUI、硬件和平台特定功能需要额外设备/权限配置。

### 14.6 Web 与翻译扩展开发

```bash
# 主 Web 工作区
cd web
pnpm install
pnpm gen
pnpm typecheck
pnpm all       # gen + typecheck + build；build 需要 bun

# 翻译扩展
cd ../frontend/translate
npm install
npm run typecheck
npm run build
```

启动翻译后端并加载扩展：

```bash
python -m package.document.translate_system.cli serve --port 8765
```

然后在 Chrome/Edge 的扩展管理页加载 `frontend/translate/`。修改 `src/*.ts` 后必须重新 `npm run build`。

---

## 15. 测试、质量门与构建

### 15.1 Python 质量命令

README 推荐的本地质量门：

```bash
ruff check .
ruff format --check .
python3 -m pytest tests/unit -q
```

定时任务模块的严格类型门：

```bash
mypy --explicit-package-bases --follow-imports=silent --ignore-missing-imports \
     butler/core/cron butler/core/schedule_api.py
```

常用定向验证：

```bash
PYTHONPATH=. pytest tests/unit/test_memory_wiring.py -q
PYTHONPATH=. pytest tests/unit/test_schedule_api.py tests/unit/test_web_contract.py -q
python3 scripts/export_web_contract.py --check
python3 scripts/check_docs_links.py
```

`pyproject.toml` 的 pytest 配置覆盖 `tests` 和 `verification`，并将多数 DeprecationWarning 视为错误；完整验证可能需要可选依赖、浏览器、显示服务和外部工具链，因此贡献时应先跑与改动相关的单元测试，再跑集成场景。

### 15.2 CI

`.github/workflows/ci.yml` 有三个 job：

1. **lint**：Python 3.11，Ruff lint/format，针对一组新模块运行 mypy；
2. **test**：`pip install .` 后运行 `tests/unit/`，带 coverage；
3. **docker**：验证 Dockerfile 能构建。

CI 当前 lint 范围主要是 `butler/` 和 `tests/`，而本地 README 推荐全仓 Ruff；两者范围不同，不要以 CI 通过代替所有本地检查。

### 15.3 翻译与端到端验证

```bash
xvfb-run -a python3 frontend/translate/scripts/verify_e2e.py
```

该脚本需要真实 Chromium 和翻译后端，验证段落注入、链接保留、三态切换、输入框翻译等浏览器行为。`tests/`、`verification/` 中还包含混合可执行文件、UI API、存储、模型配置和其他专项测试。

### 15.4 打包

```bash
python build.py --mode tui
python build.py --mode gui
python build.py --mode launcher
python build.py --mode all
```

脚本使用 PyInstaller onedir，收集 skills/config/frontend/package 和隐式导入。当前 `gui`/launcher 仍引用遗留 `frontend/program/modern_app.py`，在当前快照不能视为已验证可用；TUI 打包也应结合实际可选依赖做烟雾测试。

---

## 16. 扩展开发指南

### 16.1 新增 Skill

最小目录：

```text
skills/my_feature/
├── SKILL.md          # frontmatter：name/description，可选 provides/risk/调用策略
└── main.py           # 需要代码执行时；按 SkillManager 的入口约定实现
```

原则：

- 只有用户可独立使用、适合热插拔的功能才做 Skill；
- 核心基础设施放 `butler/core/`，通用算法放 `package/`，不要重复实现；
- 在 `SKILL.md` 清楚描述何时使用、动作和参数；
- 用 `agent.max_skill_tools` 控制工具数量，避免无意义地拆分大量单函数 Skill；
- 第三方代码必须审查，AST 检查不等于完整沙箱。

调试：

```bash
butler skill list
butler skill info my_feature
butler skill run my_feature
butler skills catalog
```

### 16.2 新增核心能力

1. 在 `butler/core/` 或 `package/` 实现真实逻辑；
2. 在 `core/capabilities/builtin.py` 中声明 `CapabilitySpec` 和薄 handler；
3. 通过 `CapabilityRegistry` 导出工具 schema；
4. 如需 CLI/Web，复用同一 handler，不复制业务逻辑；
5. 为动作、错误和权限添加单元测试。

### 16.3 新增 BHL 模块

```bash
butler hybrid new image_ops --lang cpp
butler hybrid build image_ops
butler hybrid call ping --module image_ops
```

手动实现时需保证：

- `manifest.json` 的 executable/build/source/methods 与真实文件一致；
- stdout 只输出单行 JSON-RPC 消息，调试信息写 stderr；
- response 的 `id` 与请求匹配；异步事件不带 id；
- 实现 `exit` 或允许客户端终止；
- 若提供 Python fallback，保持参数、结果和错误语义一致，并用 `via` 验证原生路径。

### 16.4 修改 API/Web 契约

1. 在 `schedule_api.py` 或相应 UI handler 修改字段；
2. 更新 `TASK_VIEW_FIELDS`/`RUN_VIEW_FIELDS` 等唯一字段声明；
3. 运行 `python3 scripts/export_web_contract.py`；
4. 在 `web/` 运行 `pnpm gen && pnpm typecheck && pnpm build`；
5. 更新测试并运行 `--check`，确保生成文件没有漂移；
6. 修改接口、参数或配置时同步更新对应文档及 `docs/index.md`。

---

## 17. 关键类与函数索引

下表用于快速定位，不替代前文调用链。

| 主题 | 类/函数 | 文件 |
| --- | --- | --- |
| 统一命令 | `main()` | `butler_launcher.py`、`butler/__main__.py` |
| 完整应用 | `Butler.__init__()`、`main()`、`handle_user_command()` | `butler/butler_app.py` |
| 轻量运行时 | `ButlerRuntime.init()/start()/stop()` | `butler/core/runtime.py` |
| DI | `ServiceSpec`、`AppContainer.resolve()/shutdown_all()` | `butler/core/container.py` |
| 服务注册 | `build_container()` | `butler/core/bootstrap.py` |
| 强类型配置 | `ButlerConfig`、`ApiConfig`、`AgentRuntimeConfig` | `butler/core/config_model.py` |
| 配置读取 | `ConfigLoader.get()/save()` | `package/core_utils/config_loader.py` |
| 模型调用 | `resolve_llm_config()`、`chat_completions_detailed()` | `butler/core/llm_providers.py` |
| Agent 主循环 | `AgentRuntime.run()` | `butler/core/agent_runtime/agent_runtime.py` |
| 完整应用适配 | `ButlerAgentBridge.create_runtime()/run()` | `butler/core/agent_runtime/butler_adapter.py` |
| 数字员工 | `Agent.get_runtime()/run_task()` | `butler/agent/agent.py` |
| 工具 | `ToolRegistry.register()/get_schemas()/execute()` | `butler/core/agent_runtime/tool_registry.py` |
| 内建工具 | `register_builtin_tools()` | `butler/core/agent_runtime/builtin_tools.py` |
| 权限 | `PermissionSystem.check()` | `butler/core/agent_runtime/permission.py` |
| 上下文 | `ContextManager.compact()/force_compact()` | `butler/core/agent_runtime/context_manager.py` |
| 事件 | `EventStream.emit()/save_to_file()/replay()` | `butler/core/agent_runtime/event_stream.py` |
| 检查点 | `CheckpointStore.diff()/rewind()` | `butler/core/agent_runtime/checkpoints.py` |
| 子代理 | `SubagentDefinition`、`SubagentManager.load_all()/delegate()` | `butler/core/agent_runtime/subagent_manager.py` |
| 技能 | `SkillManager.load_skills()/execute()/export_openai_tools()` | `butler/core/skill_manager.py` |
| 核心能力 | `CapabilitySpec`、`CapabilityRegistry.execute()` | `butler/core/capabilities/` |
| 文件记忆 | `MemoryService.remember()/search()/bootstrap()` | `butler/core/memory/service.py` |
| 统一记忆 | `UnifiedMemoryEngine.record_interaction()/unified_search()` | `butler/core/memory/memory_engine.py` |
| 任务经验 | `AgentMemory.remember()/recall()` | `butler/core/agent_memory.py` |
| 定时存储 | `ScheduleStore.create()/due()/finish_run()` | `butler/core/cron/store.py` |
| 定时执行 | `SchedulerRunner.tick()/fire()` | `butler/core/cron/runner.py` |
| Agent 定时桥 | `AgentTaskExecutor.__call__()/install()` | `butler/core/cron/agent_executor.py` |
| Dream | `DreamEngine.dream()`、`DreamOrchestrator.run()` | `butler/core/dream_engine.py`、`core/dream/orchestrator.py` |
| 自愈 | `SelfHealing.analyze_failure()` | `butler/core/self_healing.py` |
| BHL Hub | `HybridHub.discover()/build()/call()` | `butler/core/hybrid_hub.py` |
| BHL worker | `HybridLinkClient.start()/call()/stop()` | `butler/core/hybrid_link.py` |
| REST | `features_api()`、`run_api_server()` | `butler/core/api.py` |
| Web 对话 | `ui_chat.start()/poll()/stop()` | `butler/core/ui_chat.py` |
| Runner | `RunnerServer.start()/send_command_async()` | `butler/core/runner_server.py` |
| 旧意图 | `IntentRegistry.dispatch_by_llm_intent()` | `butler/core/intent_dispatcher.py` |
| 旧包系统 | `PackageLoader.install()/execute()` | `butler/package_runtime/loader.py` |
| Web 契约 | `build_contract()` | `scripts/export_web_contract.py` |

---

## 18. 当前实现边界与维护注意事项

以下是源码核对后应明确保留在 Wiki 中的事实，避免后续开发者被旧名称或宣传性描述误导。

1. **双运行时并存。**完整 `Butler` 与轻量 `ButlerRuntime` 的初始化、API 外层路由、Runner 和记忆门户不同。修改启动行为时必须分别验证 `butler tui/headless` 与 `butler start`。
2. **新旧 Agent 链并存。**原生 AgentRuntime 是默认方向，但完整应用保留意图、ExtensionManager 和解释器回退；修复工具问题时要确认实际走哪条链。
3. **现代桌面的旧入口缺失。**`butler/__main__.py`、`bin/run_modern.sh` 和 `build.py` 引用 `frontend/program/modern_app.py`，当前快照 `frontend/` 只有 `translate/`。当前可验证的 Web 使用方式是 `butler start` 或 TUI 网关加 `butler open`，不要把 `butler web` 当作默认可用路径。
4. **配置存在历史兼容层。**主 YAML 是 `config/config.yaml`，不是 `settings.yaml`；`ConfigLoader`、`ConfigManager` 和 `load_config_from_env()` 的覆盖方式并不完全等价。
5. **依赖清单存在分叉。**`pyproject.toml` 与 `requirements.txt` 不完全一致；API 依赖还有启动时安装行为。修改依赖必须验证默认安装、全量安装、CI 和 Docker。
6. **记忆类名相近但职责不同。**`MemoryService`、`UnifiedMemoryEngine`、`AgentMemory` 和 `butler.memory.MemoryManager` 不能互换；部分默认 SQLite 路径仍不同。
7. **BHL 回退是部分覆盖。**`via=fallback` 只表示有明确 Python 实现的方法被降级；没有实现时必须失败。协议文档中“所有方法都有回退”的旧概括不应作为编码假设。
8. **Web ChatJob 不是完整持久会话数据库。**后台 job 列表在内存且最多 30 个；审批、checkpoint、任务记录、经验和账本是分别持久化的。进程重启后的恢复能力要逐项判断。
9. **超时并不总能强杀工作线程。**工具/定时任务使用线程时，超时可能只代表记录终止和请求取消；涉及子进程的工具仍需单独验证进程回收。
10. **可选能力不是全平台保证。**语音、STM32/BLE、屏幕控制、Windows 注册表/卸载、播放器、OCR、浏览器和 NetGuard 都依赖平台、设备或额外服务。
11. **自动生成文件不要手改。**`capabilities/CATALOG.md`、`web/contract.json`、`web/packages/butler-client/src/generated.ts`、gRPC 生成代码和前端构建产物应按各自生成链维护。
12. **文档以代码快照为准。**README 中的功能全景包含实验性和兼容性描述；新 Wiki 已区分默认、可选、遗留与实验路径，后续变更应同步更新本页。

---

## 19. 相关文档

| 文档 | 用途 |
| --- | --- |
| [安装与启动](./start/install.md) | 用户侧安装、首次启动与故障处理 |
| [环境变量参考](./start/env-reference.md) | AI、语音、MQTT 和网关配置 |
| [Agent 运行时](./agent-runtime.md) | 工具循环、检查点、待办和预算的使用说明 |
| [Agent 扩展能力](./agent-features.md) | 子代理、长期记忆、主动代理和 MCP |
| [子代理](./subagents.md) | 子代理定义、团队和 CLI |
| [技能指南](./SKILLS_GUIDE.md) | Skill 结构、发现根、调用策略和插件导入 |
| [记忆系统](./MEMORY_SYSTEM.md) | 文件记忆、FTS5、冲突消解和接线点 |
| [定时任务](./SCHEDULER.md) | 任务类型、执行策略、recipe 和运行证据 |
| [Dream](./DREAM.md) | 记忆整合与 Dream-RSI |
| [BHL 链路](./bhl.md) | manifest、构建、路由、Agent 原生工具和限制 |
| [BHL 协议](./HYBRID_LINK_SPEC.md) | JSON-RPC 请求、响应、事件和生命周期 |
| [API Gateway](./API_GATEWAY.md) | REST、TLS、CORS、token 和 E2E |
| [Runner E2E](./RUNNER_E2E.md) | Runner 消息级加密 |
| [面板 V1](./UI_V1.md) / [面板 V2](./UI_V2.md) | Web 面板操作与交互闭环 |
| [技术债](./TECH_DEBT.md) | 历史审计快照；具体问题仍需回查当前代码 |
| [文档中心](./index.md) | 全部文档的唯一登记入口 |

---

**维护规则**：修改启动参数、配置字段、API 动作、数据路径或核心调用链时，应同步更新本 Wiki，并运行 `python3 scripts/check_docs_links.py`。若只需要某主题的深度协议或用户操作细节，优先更新对应专题文档，避免在多处复制易过时的字段清单。
