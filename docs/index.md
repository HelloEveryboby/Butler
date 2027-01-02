# Butler 文档中心

**这里是唯一入口。** `docs/` 下每一篇文档都在本页登记，并标明状态（现行 / 参考 / 报告 / 占位 / 已归档）。

> 只想把它跑起来？→ [安装与启动指南](./start/install.md)（5 分钟）→ `butler open`（打开面板）。
> 想让它替你干活？→ [面板 V2](./UI_V2.md) 的「上手还有几步」会一步步带你走。

---

## 一、按人来选路

| 你是谁 | 读这四篇就够 | 大约 |
| :--- | :--- | :--- |
| **第一次用** | [安装与启动](./start/install.md) → [面板 V1](./UI_V1.md) → [面板 V2](./UI_V2.md) → [定时任务](./SCHEDULER.md) | 40 分钟 |
| **要写技能 / 接工具** | [技能系统指南](./SKILLS_GUIDE.md) → [SKILL.md 元数据](./dev/SKILL_FRONTMATTER.md) → [技能 CLI](./SKILL_CLI.md) → [原生 Agent 运行时](./agent-runtime.md) | 1 小时 |
| **要改内核 / 排障** | [架构内参](./Butler_Code_Wiki.md) → [BHL 链路](./bhl.md) → [Agent 内核（harness）](../programs/harness/README.md) → [错误码](./dev/ERROR_CODES.md) → [技术债报告](./TECH_DEBT.md) | 2 小时 |
| **要对外介绍项目** | [README](../README.md) → [营销指南](./MARKETING_GUIDE.md) → [安全审计](./SECURITY_AUDIT_REPORT.md) | 30 分钟 |

---

## 二、新手入门（Start）

| 文档 | 讲什么 | 状态 |
| :--- | :--- | :--- |
| [start/install.md](./start/install.md) | 一键 / 手动部署、首次运行、常见问题。**唯一安装入口**（已合并旧 DEPLOY / SETUP） | 现行 |
| [start/install_en.md](./start/install_en.md) | 英文版安装指南 | 现行 |
| [start/env-reference.md](./start/env-reference.md) | `.env` 全量可选项：8 家模型服务商、语音、MQTT | 现行 |
| [OOTB_WORKFLOW.md](./OOTB_WORKFLOW.md) | 从下载到可用的自动流程（黑盒视角） | 参考（细节以 install 为准） |
| [COMMAND_SYSTEM.md](./COMMAND_SYSTEM.md) | CLI 子命令 + 自然语言指令 + 斜杠指令速查 | 现行（子命令以 `butler --help` 为准） |
| [LINUX_COMMAND_GUIDE.md](./LINUX_COMMAND_GUIDE.md) | 内置 Linux 风格命令（无模型也能用） | 现行 |
| [dev/ERROR_CODES.md](./dev/ERROR_CODES.md) | `BTL-xxxx` 错误码：人话原因 + 修复命令 | 现行 |

## 三、使用与能力（Use）

| 文档 | 讲什么 | 状态 |
| :--- | :--- | :--- |
| [TUI.md](./TUI.md) | 终端界面：品牌条 / 状态行 / 快捷键面板的数据来源，哪些指标故意没有，改界面动哪个文件 | 现行 |
| [UI_V1.md](./UI_V1.md) | 面板 V1：一个入口多个屏幕（今日/对话/活动/记忆/账单/软件/音乐）、令牌与权限 | 现行 |
| [UI_V2.md](./UI_V2.md) | 面板 V2：上手清单、面板内配模型、定时任务 CRUD、改动闭环、确认风险分级 | 现行 |
| [SELF_UPGRADE.md](./SELF_UPGRADE.md) | 自升级：VERSION、发布清单 SHA-256、锁、备份只留 3 份、健康检查与回滚 | 现行 |
| [SOFTWARE_UNINSTALL.md](./SOFTWARE_UNINSTALL.md) | 软件清理：残留扫描、勾选确认、隔离区还原、注册表导出后删除（对标 Geek Uninstaller） | 现行 |
| [MUSIC.md](./MUSIC.md) | 本地音乐：一套内核（曲库/标签/Range 流）两个外壳（面板第七屏/桌面窗口），含单文件离线版 | 现行 |
| [UI_DESIGN_SYSTEM.md](./UI_DESIGN_SYSTEM.md) | 视觉规范「安静的管家」：设计 token、去 AI 感原则 | 现行 |
| [SCHEDULER.md](./SCHEDULER.md) | 定时任务：五段 Cron、错过补跑、执行策略、固定步骤重放、运行证据 | 现行 |
| [MEMORY_SYSTEM.md](./MEMORY_SYSTEM.md) | 记忆系统：唯一权威实现、多级降级、写入与召回时机 | 现行 |
| [DREAM.md](./DREAM.md) | 做梦引擎 / Dream-RSI：闲置时回放探索策略、写出 policy | 现行（实验性） |
| [QUOTA_SYSTEM.md](./QUOTA_SYSTEM.md) | 金额与 token 额度监控、超限关断 | 现行 |
| [PORTABLE_MODE_GUIDE.md](./PORTABLE_MODE_GUIDE.md) | 便携模式：依赖装进 `lib_external/`，删目录即卸载 | 现行 |
| [NO_AI_CAPABILITIES.md](./NO_AI_CAPABILITIES.md) | 没有模型时还能做什么（纯指令模式清单） | 现行 |
| [STARTUP_CONTEXT.md](./STARTUP_CONTEXT.md) | 开机即懂：上下文预热、链路分档、语速跟随、远程控制桥 | 现行 |
| [PHONE_UI_CONTROL.md](./PHONE_UI_CONTROL.md) | 手机无障碍读屏 / 点屏（「天翼云屏」链路） | 现行 |
| [PWA_TRANSLATE.md](./PWA_TRANSLATE.md) | 移动端翻译 PWA：安装到主屏、离线可用 | 现行 |

## 四、Agent 内核与扩展（Agent）

| 文档 | 讲什么 | 状态 |
| :--- | :--- | :--- |
| [agent-runtime.md](./agent-runtime.md) | 原生 tool calling 循环、检查点与撤回、待办、预算 | 现行 |
| [agent-features.md](./agent-features.md) | 子代理、长期记忆、主动代理、MCP 接入 | 现行 |
| [subagents.md](./subagents.md) | 子代理定义（`.md` + frontmatter）、Agent Teams、CLI | 现行 |
| [SKILLS_GUIDE.md](./SKILLS_GUIDE.md) | One Folder = One Skill：什么时候该做技能、怎么写 | 现行 |
| [SKILL_CLI.md](./SKILL_CLI.md) | 技能 CLI：安装、调试、查看 schema | 现行 |
| [SKILL_MANAGER_GUIDE.md](./SKILL_MANAGER_GUIDE.md) | 技能管理器 + MarkItDown 技能用法 | 现行（§3 前端章节已过时） |
| [AI_MODEL_PLAYBOOKS.md](./AI_MODEL_PLAYBOOKS.md) | 六家模型分工：按场景选谁做、各自的做法与验收判据 | 现行 |
| [dev/SKILL_FRONTMATTER.md](./dev/SKILL_FRONTMATTER.md) | `SKILL.md` 元数据字段与降级解析规则 | 现行 |

## 五、架构与协议（Arch）

| 文档 | 讲什么 | 状态 |
| :--- | :--- | :--- |
| [Butler_Code_Wiki.md](./Butler_Code_Wiki.md) | 系统技术内参：模块分层与调用关系 | 现行（部分模块名偏旧） |
| [bhl.md](./bhl.md) | BHL 混合链路：manifest → 编译 → 路由 → JSON-RPC，`butler hybrid` 命令 | 现行 |
| [HYBRID_LINK_SPEC.md](./HYBRID_LINK_SPEC.md) | BHL 协议规范：传输层、信封、错误 | 现行 |
| [HYBRID_LINK_NOTIFIER_SPEC.md](./HYBRID_LINK_NOTIFIER_SPEC.md) | 提醒器的 BHL 通信协议 | 现行 |
| [PRD_NOTIFIER_SYSTEM.md](./PRD_NOTIFIER_SYSTEM.md) | 事件提醒系统需求文档 | 现行（PRD） |
| [hardware_protocol_v1.md](./hardware_protocol_v1.md) | 跨平台硬件通信协议 HCP v1（STM32 / Runner / 主进程） | 现行 |
| [butler_agent.proto](./butler_agent.proto) | 数字员工 gRPC 接口定义（`docs/butler_agent_pb2*.py` 是生成代码，被 `butler/core/agent_node.py` 直接导入，**不要移动**） | 现行 |
| [API_GATEWAY.md](./API_GATEWAY.md) | REST 网关：host/port/TLS/CORS/token 与 `/api/e2e/*` 信封加密 | 现行 |
| [RUNNER_E2E.md](./RUNNER_E2E.md) | Runner WebSocket 消息级端到端加密 | 现行 |
| [KARPATHY_EXAMPLES.md](./KARPATHY_EXAMPLES.md) | 代码风格范例（四原则的正反例） | 现行 |

## 六、运维、质量与产品（Ops）

| 文档 | 讲什么 | 状态 |
| :--- | :--- | :--- |
| [TESTING.md](./TESTING.md) | 测试两条轨道（`tests/` 单元 vs `verification/` 端到端）、`manual/` 人工脚本、假测试守护 | 现行 |
| [PITFALLS.md](./PITFALLS.md) | 踩坑闭环：`docs/pitfalls.toml` 登记 → 守卫（test/gate/rule）→ `scripts/check_pitfalls.py` 闸门与 commit-msg 钩子 | 现行 |
| [APPLE_DESIGN.md](./APPLE_DESIGN.md) | TUI 与网页面板的设计记录（v3 终端工作台见第 8 节） | 现行 |
| [preview/README.md](./preview/README.md) | v3 网页面板 24 张界面截图清单与重拍方法 | 现行 |
| [SECURITY_AUDIT_REPORT.md](./SECURITY_AUDIT_REPORT.md) | 安全审计：网关、Runner、NLU 边界、沙箱、凭据 | 报告（2026-11-29 快照） |
| [TECH_DEBT.md](./TECH_DEBT.md) | 技术债机械扫描 + 语义审计，P0/P1/P2 分级 | 报告（2026-12-11 快照） |
| [MARKETING_GUIDE.md](./MARKETING_GUIDE.md) | 对外宣发与种子用户获取（非技术） | 现行 |

## 七、归档与占位（Archive）

| 文档 | 说明 | 状态 |
| :--- | :--- | :--- |
| [archive/](./archive/README.md) | 归档目录说明：为什么留、以谁为准 | 目录 |
| [archive/frontend-modern-ui.md](./archive/frontend-modern-ui.md) | 3.0「空间矩阵」UI 设计史 | 已归档 |
| [archive/ui-upgrade-preview.md](./archive/ui-upgrade-preview.md) | 矩阵 UI 英文宣传页 | 已归档 |
| [archive/input-classification.md](./archive/input-classification.md) | 意图分类时代的输入说明 | 已归档 |
| [DEPLOY.md](./DEPLOY.md) / [SETUP_GUIDE.md](./SETUP_GUIDE.md) / [DEPLOY_GUIDE.md](./DEPLOY_GUIDE.md) | 只剩一句「已迁移」的跳转页，**保留原路径专为不让旧链接 404**，可以删 | 占位 |

---

## 八、文档维护规范（改文档前先看这四条）

1. **先找归属，再决定要不要新建。** 安装/部署 → `start/`；规范与错误码 → `dev/`；不再维护 → `archive/`；其余按主题放 `docs/` 根。能改现有文档就不要新增，同一个主题只留一篇「现行」。
2. **每篇开头写状态行。** 现行文档不需要；历史文档必须写 `> **状态：已归档（日期）**…以 X 为准`；一次性报告写清审计日期与范围。读者应该看三行就知道这篇还能不能信。
3. **改名或移动必须同时改引用。** 改完跑：

   ```bash
   python3 scripts/check_docs_links.py      # 断链 / 孤立文档 / 未登记文档，退出码非 0 即失败
   ```

   本页（`docs/index.md`）是唯一目录，新增或下线文档都要在这里增删一行，否则脚本会报「未登记」。
4. **文档跟代码同一个提交。** 改了 CLI 参数、接口动作、配置字段，就在同一个 PR 里改对应文档；`README.md` 只放钩子与最短路径，细节一律放 `docs/`。

> 生成代码例外：`docs/butler_agent_pb2.py` / `butler_agent_pb2_grpc.py` 是 `butler_agent.proto` 的产物，被 `butler/core/agent_node.py` 以 `from docs import ...` 导入，不属于文档，不要当文档改。
