# 🤵 Butler — 极致的本地优先（Local-First）智能管家系统

<p align="center">
  <a href="./README_EN.md"><b>🌐 English Version</b></a>
</p>

<p align="center">
  <img src="assets/butler_logo.svg" width="200" alt="Butler Logo"/>
</p>

<p align="center">
  <a href="https://github.com/HelloEveryboby/Butler"><img src="https://img.shields.io/github/stars/HelloEveryboby/Butler?style=social" alt="GitHub stars"></a>
  <img src="https://img.shields.io/badge/Language-Python%20%2B%20Go%20%2B%20C%2B%2B-blue" alt="Languages">
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-brightgreen" alt="Platforms">
  <img src="https://img.shields.io/badge/Architecture-Local--First%20%2F%20BHL-purple" alt="Architecture">
  <img src="https://img.shields.io/badge/License-MIT-orange" alt="License">
</p>

---

## 💡 一句话 Hook

> **Butler** 是一个完全基于 **Local-First（本地优先）** 哲学构建的硬核智能管家系统。它以 Python 为核心编排器，通过高性能二进制混合链路（BHL）协同 C++/Go/Rust，不仅能为您管理全套本地 Office/PDF 文档、构筑秒级降级的向量记忆库，更具备 AI 驱动的系统自愈与后台“做梦”记忆整合引擎。这是一个真正运行在您本地设备上的数字生命。

---

## 📚 文档

**全部文档只有一个入口：[docs/index.md](./docs/index.md)**（按「新手 / 写技能 / 改内核 / 对外介绍」四条路分流，每篇标了状态）。

| 想做什么 | 直接看 |
| :--- | :--- |
| 装起来、跑通第一次 | [安装与启动指南](./docs/start/install.md) · [`.env` 全量参考](./docs/start/env-reference.md) |
| 打开面板开始用 | [面板 V1](./docs/UI_V1.md) · [面板 V2](./docs/UI_V2.md) · [定时任务](./docs/SCHEDULER.md) |
| 写技能 / 接子代理 | [技能指南](./docs/SKILLS_GUIDE.md) · [Agent 运行时](./docs/agent-runtime.md) · [子代理](./docs/subagents.md) |
| 看架构 / 排障 | [架构内参](./docs/Butler_Code_Wiki.md) · [BHL 链路](./docs/bhl.md) · [错误码](./docs/dev/ERROR_CODES.md) |
| 查现状与欠账 | [安全审计](./docs/SECURITY_AUDIT_REPORT.md) · [技术债](./docs/TECH_DEBT.md) |

> 文档与代码同仓同 PR：改了参数、接口、配置，就改对应文档并在 `docs/index.md` 登记；
> 提交前跑 `python3 scripts/check_docs_links.py`（断链 / 未登记 / 归档缺状态 会直接失败）。

---

## ⚡ 杀手级特性（Killer Features）与痛点重塑

### 1. One Folder = One Skill（极简热插拔插件系统）
* ❌ **痛点**：传统 AI 系统的功能扩展极其恶心，各种配置文件、注册逻辑散落在各处，牵一发而动全身。
* 💎 **解决**：Butler 采用强健的模块化低耦合架构。**任何一个功能目录只需包含 `SKILL.md` 和代码，即可在运行时自动扫描、热加载并直接由 LLM 感知**。零污染、高便携，开发一个新功能只需新建一个文件夹。

### 2. BHL (Python + C++/Go/Rust/C) 混合链路架构 `[Runnable]`
* ❌ **痛点**：纯 Python 构建的 Agent 往往是“花架子”，在需要高并发网络、低延迟计算或高安全性的底层硬核操作时，性能拉胯。
* 💎 **解决**：**Butler 并非空中楼阁**。C 写的系统工具、C++ 的计算/文档/视觉、Go 的并发网络与审计、Rust 的哈希加密，全部通过统一的 **JSON-RPC 行协议**挂在同一条链路上；`HybridHub` 负责按 manifest 自动构建、方法路由、懒启动、超时重启与 Python 回退，调用结果用 `via` 标明 `native:<语言>` 还是 `fallback`。Agent 可直接用 `native_call` 工具调用任意语言模块（详见 [docs/bhl.md](./docs/bhl.md)）。

  ```bash
  butler hybrid status
  butler hybrid build
  butler hybrid call factorize --params '{"number": 91}'
  butler hybrid new image_ops --lang cpp   # 新模块脚手架（C/C++/Go/Rust/Python）
  ```
  一次性 CLI 工具也能用 `"protocol": "cli"` 接进同一路由。

### 3. 永不丢失的多级降级记忆库（Redis ➔ Zvec ➔ SQLite） `[MVP Ready]`
* ❌ **痛点**：市面上绝大多数 RAG 本地知识库项目脱离了重度云端向量数据库或巨型 Docker 环境就无法运行。
* 💎 **解决**：Butler 独创**多级降级策略**。系统启动时会优先检测 Redis 向量库环境；若不具备，则自动切换到极速的本地 **Zvec 嵌入式向量数据库**（阿里云开源）；若仍受限，则自动降级到本地 **SQLite（支持 FTS5 全文搜索）**。确保系统在完全离线、无多余依赖的情况下依然具备秒级语义搜索和长短期记忆能力！

### 4. 🌙 独创做梦引擎 (Dream Engine) 与 AI 自愈系统 (Self-Healing) `[Runnable / Experimental]`
* ❌ **痛点**：Agent 长时间运行会积累大量的冗余交互日志，导致上下文膨胀，且执行过程遇到偶发异常极易直接崩溃或阻塞。
* 💎 **解决**：
  * **做梦引擎 (Dream Engine) `[Experimental]`**：在深夜或系统闲置时，Butler 会自动感知系统负载，在后台将过去 3 天的冗余交互日志通过 LLM 进行深度提炼和修剪，将碎片日志升级为结构化的事实记忆，并持久化于 `MEMORY.md`。
  * **Dream-RSI 递归自我改进 `[Runnable]`**：把每次发现任务的结构化历史（发现树）当作**回放模拟器**，在闲置时"做梦"——零执行成本地回放成百上千个替代探索策略；先 `plan_grid` 规划"分支数 × 细化数"，再按 beta 扫描与 Pareto 目标（AUC − λ·并行惩罚）选出不退化的改进策略，写回 `data/dream/policy.json` 供下一轮重部署。只改进探索策略，底层 discovery agent / evaluator 保持不变。详见 [docs/DREAM.md](./docs/DREAM.md)。
  * **API 安全网关与端到端加密 `[Runnable]`**：`api_gateway` 配置 host/port/TLS/CORS/token；敏感调用走 `/api/e2e/*` 的 AES-256-GCM 应用层信封；Runner WebSocket 同样支持消息级 E2E。详见 [docs/API_GATEWAY.md](./docs/API_GATEWAY.md) 与 [docs/RUNNER_E2E.md](./docs/RUNNER_E2E.md)。
  * **自愈系统 (Self-Healing) `[Experimental]`**：在任何执行链条中发生异常（如端口占用、API 报错、命令超时等），AI 驱动的自愈模块会自动捕捉错误日志，调用 LLM 制定修复或降级重试方案并自主执行，实现无人工干预的自给自足。

---

## 📦 零配置开箱即用（便携模式，拒绝环境污染）

为了避免“环境配置地狱”，Butler 自研了 `dependency_manager.py` 和绿色便携运行时。

> **💡 完全隔离，解压即用：**
> Butler 支持完全便携模式。只需运行 `bin/install.sh`，系统会自动将所有第三方重度依赖（包括 Python 环境、科学计算、音频处理库等）隔离安装至项目文件夹内的 `lib_external/` 目录，不往您的系统全局环境中拉取任何库。解压即用，删文件夹即完美卸载。

### 一键极速部署（推荐，支持完全静默安装与环境隔离）

只需在终端输入一行指令，即可全自动完成依赖自检、Python 沙箱隔离构建、极速 `uv` 包管理器搭建、及 CLI 快捷指令注册：

* **Linux / macOS**:
  ```bash
  curl -fsSL https://raw.githubusercontent.com/HelloEveryboby/Butler/main/scripts/install.sh | bash
  ```
  *(注：如需在部署时直接无感注入 API 密钥，可在前面追加环境变量，如：`DEEPSEEK_API_KEY="sk-xxx" curl -fsSL https://... | bash`)*

* **Windows (PowerShell)**:
  ```powershell
  irm https://raw.githubusercontent.com/HelloEveryboby/Butler/main/scripts/install.ps1 | iex
  ```
  *(注：Windows 同样支持链式预注密钥：`$env:DEEPSEEK_API_KEY="sk-xxx"; iex (irm https://raw.githubusercontent.com/HelloEveryboby/Butler/main/scripts/install.ps1)`)*

部署完成后，在任意新终端窗口直接运行 **`butler doctor`** 即可对系统执行体检，或者通过 **`butler start`** 拉起数字员工！

---

### 手动快速启动（经典模式）

1. **克隆仓库：**
   ```bash
   git clone https://github.com/HelloEveryboby/Butler.git
   cd Butler
   ```

2. **一键启动：**
   * **Windows**: 双击 `bin\run.bat`（或 `bin\run_modern.bat` 开启现代 Web UI）。
   * **Linux/macOS**: 运行 `./bin/run.sh`（或 `./bin/run_modern.sh` 开启现代 Web UI）。
   * *注：系统会自动为您安装必要本地依赖并弹出配置向导。*

3. **统一命令入口（推荐）：** 将 `bin/` 加入 PATH 后，即可像一键安装的用户一样使用 `butler` 命令：
   ```bash
   export PATH="$PWD/bin:$PATH"   # Linux/macOS（写入 ~/.bashrc 可永久生效）
   butler init      # 3 分钟首次配置向导（选服务商 + Key 校验 + 示例任务）
   butler doctor    # 系统体检
   butler start     # 启动服务
   butler tui       # 终端交互界面
   ```
   *Windows 用户可将 `%CD%\bin` 加入系统 PATH，或直接运行 `bin\butler.bat`。*

4. **极简配置：**
   首次启动会自动从 `.env.example` 生成 `.env`（也可手动复制），**您只需填入一个 `DEEPSEEK_API_KEY` 即可跑通核心 AI 流与全部本地 RAG 逻辑**：
   ```env
   DEEPSEEK_API_KEY="您的_deepseek_api_密钥"
   ```
   > 其余可选项（其他 AI 服务商 / 语音 / MQTT 等）请参考 **[完整环境变量参考](./docs/start/env-reference.md)**。

5. **升级与回滚：** `butler upgrade status` → `butler upgrade check` → `butler upgrade apply --from-zip <包> --manifest manifest.json`。
   升级前备份、逐文件校验 SHA-256、失败自动回滚，细节见 [docs/SELF_UPGRADE.md](./docs/SELF_UPGRADE.md)。
6. **打开面板（一个入口，六个屏幕）：**
   ```bash
   butler tui        # 起网关
   butler open       # 另一个终端：打印带令牌的地址并打开浏览器
   ```
   `今日 / 对话 / 活动 / 记忆 / 账单 / 软件` 六屏，首页先告诉你「有什么等**你**点头」，
   每个「做完了」都带证据，失败不会凭空消失，花费按次计价可查。
   模型可以就在页面里接上（写本机 `.env`，不用回终端）；定时任务能建、能停、能看运行记录；
   对话结束后直接看「这次改了哪些文件 / 撤回」。详见 **[docs/UI_V1.md](./docs/UI_V1.md)** 与 **[docs/UI_V2.md](./docs/UI_V2.md)**。
   > `/api/features/*` 现在需要 Bearer 令牌；`butler open` 会自动准备（`data/api_token`，0600），
   > 旧的 `/ui/schedule` 控制台第一次打开时需要在右上角设置里填一次同一令牌。

---

## ⚙️ 核心功能全景图

除了硬核底层之外，Butler 已经内置了大量杀手级应用：

* 🤖 **原生 Agent 运行时**：聊天与 `butler agent run` 都由 LLM 原生 tool calling 驱动——自主选择内置工具（read/write/edit/bash/checkpoint/todo…）与 Butler 技能，连续执行直到任务完成，全过程落库可追溯（详见 [docs/agent-runtime.md](./docs/agent-runtime.md)）。
* 🧮 **Token 计量与预算**：每次 LLM 调用的输入/输出 token 都分开记（提供商给了就用真值，没给按字符估算并标 `estimated`），`run()` 返回 `usage`、`butler agent run` 直接打一行用量；按模型单价**逐次调用**折算成本（内置价取自各家官方定价页：DeepSeek 峰谷价、Anthropic 5 分钟/1 小时两档缓存写入、方舟与智谱按输入长度阶梯、美元与人民币分开累计），未知模型标 `priced: false` 而不是算成 0；`agent.max_tokens` / `agent.max_cost` 到顶就停（`budget_exceeded`，状态 `incomplete`），定时任务无人值守也不会跑飞。
* ♻️ **Agent Pro（检查点 / 待办）**：`write`/`edit`/`delete`/`move` 动手前先把原文件存一份，按轮记账；改错了 `checkpoint(action=rewind)` 一句撤回最近一轮（新建文件连删），`checkpoint(action=diff)` 看这一轮到底改了什么，工具返回里本来就带 unified diff；多步任务用 `todo` 写清单，`- [x]` 渲染 + 进度，同轮只允许一项 `in_progress`（详见 [docs/agent-runtime.md](./docs/agent-runtime.md)）。
* 🧠 **子代理（Claude Code 同款）/ 长期记忆 / 主动代理 / MCP**：`task` 工具把子任务委派给隔离上下文的子代理，一个 `.md` + frontmatter 就能定义（工具白名单、独立模型、独立权限），可直接复用 `~/.claude/agents` 与 `.claude/agents` 里的现成定义；用 `title` 起中文名、`team` 归队（Agent Teams），`@team` 一条指令让整队并行干活；支持同回合并行派发、默认不允许再嵌套；`butler subagent list|show|run|new|dirs` 可查看与试跑（详见 [docs/subagents.md](./docs/subagents.md)）。任务经验沉淀进 `MEMORY.md` 并在同类任务时召回；`butler agent schedule` 管理定时任务；配置 MCP server 后自动获得 `mcp_<server>_<tool>` 工具（详见 [docs/agent-features.md](./docs/agent-features.md)）。
* 🎙️ **多模态语音交互**：支持本地/百度双端语音。缺省状态下默认走 `LocalVoiceEngine`（本地 Whisper + 离线语音合成），百度云/Picovoice 作为进阶选项，完全免除 Key 申请门槛。
* 📊 **Excel 财务大师 & PDF 助手**：内置高级 Excel 创建与计算公式引擎、多格式文档清理转换工具（基于 Microsoft / LibreOffice 互通规范），一键处理本地繁杂表格。
* 🎵 **影音娱乐多媒体中心**：具备盘符级及挂载点（`/media` / `/mnt`）自动扫描功能，完美支持跨盘多媒体播放，还附带了背景历史的离线百科问答。
* 🧭 **开机即懂（上下文预热 / 链路分档 / 语速跟随 / 远程控制桥）**：仓库结构与入口预计算成指纹缓存，git 一变就重建，Agent 不再每轮从头 `ls`+`grep` 烧 token；设备与主机按同网直连 > 跨网中继 > 手机热点 > eSIM 分档选路；语音输出的语速跟随对方（0.75–1.35 限幅）；手机端（笔记里的「天翼云屏」= 手机无障碍控制）经 `BTL` 签名命令白名单读屏/点屏，seq 单调拒重放（详见 [docs/STARTUP_CONTEXT.md](./docs/STARTUP_CONTEXT.md)）。
* 🗓️ **定时任务（执行型：到点真的去做）**：一次、每 N 分钟/小时、每天、工作日、每周、每月、自定义五段 Cron，各带时区；可继续已有会话或每次开新会话；错过只补跑一次、周期不重放，会话忙自动延后；到期与「立即执行」默认真的跑一轮 Agent——带 `browser` 工具（无头 Chromium + 持久登录态）可以领 Steam/Epic 限免、查单、填表，`schedule_state` 记住「这周已领过」「上次的地址」，跑通一次后自动固化成**固定步骤**（`schedule_recipe`）：之后到点直接重放、不调模型，页面一变校验不过就当场退回 Agent；每个任务带执行策略（域名白名单 / 只读 / 是否允许花钱），默认能领免费、不能下单，点到支付类按钮会停下并落成「需确认」通知；每次执行留状态、耗时、输出摘要与证据链接，通知分四档；控制台在 `/ui/schedule`（TS 编写，字段类型由 Python 契约生成）（详见 [docs/SCHEDULER.md](./docs/SCHEDULER.md)）。
* 🌐 **沉浸式网页翻译（对齐沉浸式翻译）**：`frontend/translate` 是一个可直接加载的 MV3 扩展（v0.3.0），把本机翻译后端（缓存 / 术语表 / 翻译记忆 / 文档上下文 / 可信度门禁）接到任意网页：段落级双语、原文不丢、排版不变；滚动懒翻 + SPA 增量；段内 `<a>`/`<code>` 用占位还原，`<pre>` 与 `translate=no` 一律不碰；双语 / 仅译文 / 关闭 / 悬停段四态（`Alt+T`/`Alt+W`/`Alt+S`）；译文 18 种样式 + 原文上/下位置 + 字号 + 自定义 CSS；网站规则（总是 / 从不 / 双语 / 仅译文）；iframe 与开放 Shadow DOM；按住 `Alt` 悬停即时译；划词即译气泡（朗读/复制）；输入框三击空格 / `Alt+I`（替换或保留原文）；页面浮球；AI 术语库增删、翻译源与专家预设切换；内置 pdf.js 的 **PDF 页内双语阅读**；**YouTube / B站 / 原生 `<video>` 字幕双语**；**图片 OCR 翻译浮层**；**文档双语导出**（PDF/EPUB/TXT/MD/HTML/SRT/VTT）。后端新增 `export.document` / `glossary.remove` / `providers.*` / `preset.*` 协议动作；逆向对照证据见 `docs/TRANSLATE_PARITY.md`。自检：`xvfb-run -a python3 frontend/translate/scripts/verify_e2e.py`（真 Chromium + 真 WS 后端，34 项断言）+ `pytest tests/translate_system`（92 passed）。
* 🔌 **外设 HAL 联动安全机制**：
  * **硬件零异常保障 `[Experimental]`**：集成了 USB 显示屏、红外/蓝牙模块和 STM32 单片机网关。当用户在无硬件环境下使用时，系统会自动捕捉并进入纯软件管家模式，不抛出任何阻断错误。
  * **零信任 SecretVault `[MVP Ready]`**：使用 PBKDF2 和 AES-256-GCM 本地加密保存第三方凭据。

---

## 🏗️ 仓库结构

```text
├── butler/                   # 智能管家核心处理器与主编排器
│   ├── core/                 # KAIROS 自动化引擎 (NLU, 记忆, 自愈, 做梦)
│   ├── gui/                  # 配置与初始化向导 (Tkinter GUI)
│   ├── hal/                  # 硬件抽象层，连接物理世界与驱动
│   └── butler_app.py         # 系统主启动入口
├── package/                  # 模块化独立通用包分类 (安全/文档/算法/网络)
├── programs/                 # 其他语言的专用模块 (C/C++/Go/Rust/TS…)
│   └── harness/              # Agent 内核 (Go, 零依赖): 统一 Loop/事件流/沙箱/权限门
├── skills/                   # One Folder = One Skill 热插拔技能目录
├── bin/                      # 一键式跨平台快捷启动脚本 (.sh / .bat)
└── docs/                     # 深度文档与技术 Wiki
```

---

## 🧪 本地质量门（提交前自检）

CI 与本地用同一套命令，跑完这三条再提 PR：

```bash
ruff check .            # 全仓静态检查（入口脚本/依赖注入的豁免写在 pyproject.toml）
ruff format --check .   # 格式一致性，本地可先 ruff format . 自动重排
python3 -m pytest tests/unit -q
```

类型检查目前只对定时任务模块做门禁（存量模块仍在补注解）：

```bash
mypy --explicit-package-bases --follow-imports=silent --ignore-missing-imports \
     butler/core/cron butler/core/schedule_api.py
```

> 若某处确实需要破例，请在 `pyproject.toml` 的 `[tool.ruff.lint.per-file-ignores]` 里按文件+规则写明理由，而不要在代码里撒 `# noqa`。

---

## 🤝 参与贡献

Butler 具有极其规范且优雅的设计。如果您想贡献属于您的技能（Skill），请参考：
* 👉 **[贡献者规范与快速创建技能指南](./docs/SKILLS_GUIDE.md)**
* 👉 **[系统技术内参：Butler 架构深度解密](./docs/Butler_Code_Wiki.md)**

---

## 📄 开源协议

本项目采用 [MIT License](./LICENSE) 协议。
