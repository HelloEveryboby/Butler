# 子代理（Subagents）

Butler 的子代理与 Claude Code 的 subagent 是同一套思路：主 Agent 把一件边界清晰的事交给专职子代理，
子代理在**独立的上下文窗口**里用自己的工具权限干活，只把结论摘要回给主 Agent。

## 为什么要有它

主对话的上下文会被搜索、试错、临时输出撑爆。子代理把这些"脏活"放到另一个上下文里跑，
主对话只留一段结论——这既省 token，也让主 Agent 的判断不被中间过程干扰。

## 怎么定义

一个 Markdown 文件 + YAML frontmatter，放到下面任意目录即可被自动发现：

| 优先级 | 目录 | 用途 |
|---|---|---|
| 低 | `butler/core/agent_runtime/subagents/` | 内置 explorer / reviewer / worker |
| ↑ | `~/.butler/agents/` | 你的全局子代理 |
| ↑ | `<项目>/.butler/agents/` | 项目级子代理（推荐） |
| ↑ | `~/.claude/agents/` | 直接复用 Claude Code 的全局子代理 |
| 高 | `<项目>/.claude/agents/` | 直接复用 Claude Code 的项目级子代理 |

同名时后面的覆盖前面的，所以「项目级」会盖掉「用户级」。

```markdown
---
name: security-auditor
description: 只做安全审计：注入、越权、密钥泄漏、依赖风险
tools: [read, grep, glob, ls]     # 留空 = 继承父会话所有工具
disallowed_tools: [bash]          # 拒绝列表优先于允许列表
model: gpt-4o-mini                # 子代理换便宜模型；inherit = 沿用主会话
max_turns: 20
permission_mode: plan             # 可选：plan/accept_edits/default...
allow_nesting: false              # 是否允许它再派子代理（默认不允许）
---
你是安全审计员。只报有证据的问题，每条给出 文件:行号 和修复建议。
```

`description` 最关键：LLM 就是靠这句话判断"这个任务该不该交给它"。

## 怎么用

```bash
butler subagent list                 # 有哪些子代理、用哪些工具、来源文件
butler subagent show reviewer        # 看完整定义和系统提示
butler subagent run explorer "找出 butler/core 里所有注册工具的地方"
butler subagent new my-helper        # 生成模板到 ./.butler/agents/
butler subagent dirs                 # 每个扫描目录实际加载了几个
```

在对话里不需要敲命令，直接说事就行；主 Agent 会在需要时调用 `task` 工具委派：

- 单个委派：`task {agent: "reviewer", prompt: "审查 butler_cli.py 的参数解析"}`
- 并行委派：同一回合多次调用 `task`，或一次传 `tasks: [{agent, prompt}, ...]`
- 不指定 `agent` 时按 `description` 做关键词兜底匹配，再不中就用 `explorer`

## 隔离边界（和主 Agent 的区别）

| 维度 | 主 Agent | 子代理 |
|---|---|---|
| 上下文 | 整段对话历史 | 全新窗口，只拿到任务描述 |
| 系统提示 | 主提示 | 定义文件里的正文 |
| 工具 | 全量 | 按 `tools` / `disallowed_tools` 裁剪，且默认拿不到 `task` |
| 权限 | 当前模式 | 不继承 `BYPASS_PERMISSIONS`，回落 `DEFAULT` |
| 模型 | 主模型 | 可用 `model:` 单独指定 |
| 回传 | — | 只有最终一段文本，中间工具调用留在子代理记录里 |

## 嵌套

默认 `max_depth = 1`：子代理拿不到 `task` 工具，不能再派子代理（与 Claude Code 一致）。
确实需要多层时，在定义里写 `allow_nesting: true`，并把 `SubagentManager(max_depth=N)` 放到 N，
硬上限是 5 层。

## 事件与可观测

每次派发都会在事件流里留下 `subagent_spawn` 和 `subagent_return`（含 agent 名、轮次、stop_reason），
TUI / API 都能看到一次委派从开始到结束的边界。

## 已知边界

- 子代理之间不共享文件之外的任何状态；需要交接就写进文件或记忆。
- 并行派发是线程级的，同一批里若有两个 `worker` 同时改同一个文件，仍会互相覆盖——按目录切分任务。
- 子代理的 token 消耗计入全局配额，但不会出现在主对话的消息列表里。

## 工具白名单的三种写法

```yaml
tools: [read, grep]     # YAML 列表
tools: read, grep       # 逗号串（Claude Code 常见写法）
tools: inherit          # 显式继承（等价于不写；all / * 同义）
```

不写或写 `inherit` 时继承父会话全部工具，但 `task` / `list_subagents`
永远被摘掉——这是「默认禁止嵌套」的实际落点。要让下一层还能派活，
定义里写 `allow_nesting: true`（深度硬上限 5 层）。

## 项目级定义按「你执行 butler 的目录」解析

`butler` 启动器为了跑包会把子进程的工作目录固定到仓库根，所以
`<你的项目>/.butler/agents`、`<你的项目>/.claude/agents` 不会因为
`cwd` 被改写而失效：启动器会把调用时的目录写进 `BUTLER_INVOKE_CWD`，
`SubagentManager.search_dirs()` 优先用它作为项目根。

```bash
cd ~/work/my-service          # 你的项目，里面有 .claude/agents/reviewer.md
butler subagent list          # 这里的 reviewer 会覆盖 Butler 内置的同名定义
```
