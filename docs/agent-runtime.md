# 原生 Agent 运行时（AgentRuntime）

Butler 现在用 **LLM 原生 tool calling 循环**执行任务，而不是「意图分类 + 字典派发」。
本文说明改了什么、怎么配置、怎么验证。

## 之前的问题

| 路径 | 旧行为 |
| --- | --- |
| `butler agent run` | `butler/agent/` 的 Planner 按关键词返回硬编码三步；Executor 找不到包就返回拟真假文本；第一步就 `该包被禁用` |
| 聊天主循环 | `Butler._autonomous_agent_loop` 让 LLM 输出 intent + entities，再查表派发；LLM 不能自主连续调用工具 |
| `AgentRuntime` | 实现完整（循环/权限/子代理/MCP/压缩），但 `ButlerAgentBridge` 从未被实例化，且 `_create_llm_handler()` 漏了 `return handler`，等于永远拿不到 LLM |

## 现在的结构

```text
用户输入
   │
   ├─ Butler 聊天 ──► ButlerAgentBridge ─┐
   │                                     ├─► AgentRuntime 循环
   └─ butler agent run ──► Agent ────────┘        │
                                                  ├─ LLM（OpenAI 兼容：DeepSeek/OpenAI/Ollama…）
                                                  ├─ 工具：read/write/edit/bash/glob/grep…
                                                  ├─ 工具：Butler 技能（calculator、xlsx_recalc…）
                                                  └─ 每轮 tool 结果回灌 → 继续，直到 end_turn
```

* `butler/core/agent_runtime/skill_tools.py`：把 `SkillManager` 的技能注册成标准工具
  （名字清洗、`action`/`kwargs` 参数透传、`entities` 兼容旧式技能、结果收敛）。
* `butler/agent/agent.py`：`Agent.run_task` 直接驱动 `AgentRuntime`，任务状态写入
  SQLite `tasks` 表（表缺失时自动补建）。
* `butler/core/agent_runtime/butler_adapter.py`：技能工具注入、权限模式、系统提示词、
  `echo_assistant` 开关；修复 LLM 回调未返回的 bug。
* `butler/butler_app.py`：`Butler.__init__` 创建 `agent_bridge`；`_autonomous_agent_loop`
  优先走新运行时，异常时自动回退旧流程。

## 配置（`config/config.yaml`）

```yaml
agent:
  runtime: true            # 聊天主路径使用 AgentRuntime
  max_turns: 25            # 单任务最大轮次
  max_skill_tools: 40      # 注册为工具的技能上限，0 = 不限制
  permission_mode: default # default | accept_edits | auto | plan | bypass_permissions
  auto_confirm: true       # 无 UI 时自动批准非只读工具（自毁命令始终拒绝）
  expose_intents: false    # 额外把意图处理器注册为工具
  max_tokens: 0            # 单任务 token 上限（输入+输出），0 = 不限
  max_cost: 0              # 单任务花费上限，配合下面单价使用
  price:
    input_per_million: 0   # 输入每百万 token 单价
    output_per_million: 0  # 输出每百万 token 单价
```

技能工具默认是 `require_confirm`：GUI 走原有确认弹窗，headless/CLI 由
`auto_confirm` 决定，`rm -rf /`、`mkfs`、`dd if=` 等命令永远拒绝。

## Agent Pro：检查点与待办

两块对标 Claude Code 的能力，都在运行时内，不依赖外部服务。

**检查点（`checkpoint` 工具）**：`write` / `edit` / `multi_edit` / `delete` / `move` / `copy`
在动手前把原文件内容存进 `data/checkpoints/blobs`（按 sha 去重），并在 `data/checkpoints/checkpoints.db`
记一条「第几轮、哪个工具、哪个文件、改动前是否存在」。主循环每轮开始前把
`(session_id, turn)` 写进检查点作用域，所以按轮撤回是准的：

```text
checkpoint(action=list)                 # 最近 10 轮各改了哪些文件
checkpoint(action=diff, turn=3)         # 第 3 轮的改动前 → 现在
checkpoint(action=rewind)               # 撤回最近一轮，新建的文件会被删掉
checkpoint(action=rewind, turns=2)      # 撤回最近两轮
```

`write` / `edit` / `multi_edit` 的返回里直接附带紧凑 unified diff（最多 40 行），
模型和用户都不用再 `read` 一遍才知道改了什么。撤回是幂等的：同一轮撤两次，第二次返回空。

**待办（`todo` 工具）**：`write` 覆盖整张清单（`content` + `status`：`pending` /
`in_progress` / `completed`），`list` 看进度，`clear` 清空；同一会话只允许一项
`in_progress`。清单落在 `data/agent_todos/<session>.json`，按会话隔离，渲染成
`- [x]` 形式并带 `进度：2/5`。

两块都失败降级：检查点写不进去只记日志、不会挡住正常写盘；清单读坏了当空清单。

## Token 计量与预算

每次 LLM 调用都记账，来源优先用提供商的 `usage`（OpenAI 兼容的
`prompt_tokens`/`completion_tokens`，或 Anthropic 风格的 `input_tokens`/`output_tokens`）；
提供商没给就按字符估算（中文按字、英文 4 字符 1 token），并在结果里标 `estimated: true`。

记账落在 `AgentRuntime.usage`，随手可见：

* 每轮 `TURN` 事件带 `tokens_used`（累计）；
* `runtime.run()` 返回 `usage`：`{prompt_tokens, completion_tokens, total_tokens, calls,
  estimated, cost, max_tokens, elapsed_sec}`；
* `Agent.run_task()` 的返回同样带 `usage`，`butler agent run` 会打一行「用量: … tokens（输入/输出，N 次调用）」；
* 定时任务的运行日志里记一行用量，不塞进任务输出（避免污染汇报文本）。

### 按模型计价（缓存 / 推理分项）

各家 `usage` 的口径不一样，`model_pricing.py` 先归一成五个数，再按模型单价算钱：

| 统一字段 | OpenAI | DeepSeek | Anthropic |
| --- | --- | --- | --- |
| `prompt_tokens`（全部输入） | `prompt_tokens` | `prompt_tokens`（hit+miss） | `input_tokens` + cache_read + cache_creation |
| `cached_tokens`（命中缓存） | `prompt_tokens_details.cached_tokens` | `prompt_cache_hit_tokens` | `cache_read_input_tokens` |
| `cache_write_tokens`（写缓存） | — | — | `cache_creation_input_tokens` |
| `completion_tokens` | `completion_tokens` | `completion_tokens` | `output_tokens` |
| `reasoning_tokens`（其中推理） | `completion_tokens_details.reasoning_tokens` | — | — |

计费公式：

```text
普通输入 = 全部输入 − 缓存命中 − 写入缓存   × 输入单价
缓存命中                                 × 缓存命中单价（没配就按输入价）
写入缓存                                 × 写入缓存单价（没配就按输入价）
普通输出 = 输出 − 推理 token              × 输出单价
推理 token                               × 推理单价（没配就按输出价）
```

单价解析顺序：`agent.price.models`（精确 → 前缀，长键优先）→ 内置参考价 →
`agent.price.input_per_million` / `output_per_million` → 都没有则标 `priced: false`，
成本记 0 但**明确标注未计价**，不会把未知模型算成免费。

```yaml
agent:
  price:
    models:
      deepseek-chat: {input_per_million: 0.27, output_per_million: 1.10, cached_input_per_million: 0.07}
      claude-sonnet-4: {input_per_million: 3, output_per_million: 15, cached_input_per_million: 0.3, cache_write_per_million: 3.75}
```

内置参考价覆盖 DeepSeek / GPT-4o / o 系列 / Claude 3.5-4 的常见型号（USD / 百万 token），
**是公开标价的参考值，会随官方调价变化，只用于估算、不对账**；走商务价时用上面这张表覆盖。

`usage.to_dict()` 里因此多了 `cached_tokens`、`cache_write_tokens`、`reasoning_tokens`、
`model`、`currency`、`priced`、`price_source` 和逐项 `breakdown`。

预算两道闸：`agent.max_tokens`（token）与 `agent.max_cost`（按 `agent.price.*` 折算）。
任一超出就在下一轮开始前停下，`stop_reason=budget_exceeded`，任务状态记 `incomplete`
——不会假装成功，也不会继续烧钱。默认都是 0，即不限。

## 验证

```bash
# 单元 + e2e（174 个 Agent 相关用例）
python -m pytest tests/unit/test_agent_native_loop.py \
    tests/unit/test_agent_runtime_context.py \
    tests/unit/test_agent_runtime_tools.py \
    tests/integration/test_agent_runtime_e2e.py -q

# 真实跑一个任务（需要已配置 LLM）
butler agent run supervisor "把当前目录的 Python 文件列出来并统计行数"
```

输出会显示 `任务状态 / 轮次 / 工具调用链 / 成果汇报`，同时写入 `tasks` 表。

## 已知限制

* 必须有可用的 LLM 提供商；没有 Key 时 `butler agent run` 会明确报错，不会再假装完成。
* 技能是否可执行取决于其依赖是否安装；缺依赖时工具会返回真实错误，由 LLM 决定换方案。
* 技能工具 + 内置工具过多会让首轮请求偏大；可用 `agent.max_skill_tools` 限流，
  或用 `agent.expose_intents` 控制是否再叠加意图工具。
