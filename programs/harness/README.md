# Butler Harness 内核（Go）：P0 闭环 + P1 六项 + P2 沙箱/基准 + P2.5 筛选·排序·校验

对标主流 harness（Claude Code / Codex CLI / Cursor / OpenClaw / HarnessAgent / LangChain）后，
把"必须是运行时底座、模型改不动的部分"提炼成可运行的最小内核。零第三方依赖，`CGO_ENABLED=0` 单文件分发。

设计依据见《Butler-Harness 能力对齐方案》（项目资料，未随代码入库）。

- **P0 已完整落地**：统一 loop + 事件流、五层压缩、权限网关、追加式 session（resume/fork/rewind + 计划落盘）、工具契约。
- **P1 已完整落地**：生命周期钩子、子 agent 隔离 + summary-only、技能渐进披露、计划模式、分层记忆。
- **P2 已落地 2/3**：`bwrap` 沙箱（只读根 / 工作区按模式 / 断网 / 密钥遮盖 + 命令筛选）与 trace 行为骨架基准（replay 比对）。
  「自改进闭环」未做——它必须先有稳定的 eval 才谈得上自改。
- **P2.5 已落地（筛选 / 排序 / 校验）**：命令校验从正则升级为 shell 语法分析（`internal/shellq`）、
  工具候选收敛（`internal/toolret`：recall@5 = 1.00，常驻 schema 只带 top-k + 核心工具）、
  仓库地图中心性排序（`internal/repomap`：个性化 PageRank + IDF 种子 + token 预算渲染）。

## 能力 ↔ 验收闸门（每条都有自动测试守着）

| 档 | 能力 | 实现 | 闸门（`go test ./acceptance`） |
|---|---|---|---|
| P0 | 统一 Agent Loop + 事件流 | `internal/loop` `internal/event` | `TestTwoSubscribersSeeIdenticalStream`：两个订阅者逐条一致 |
| P0 | 五层上下文压缩 | `internal/compact` | `TestBuriedFactSurvivesHeavyCompaction`：第 3 轮埋的事实，第 42 轮仍答得出 |
| P0 | 权限网关（deny-first + R0–R3） | `internal/policy` | `TestR3AlwaysSurfacesConfirmCard`（含 30 例单元表） |
| P0 | 追加式 session + resume/fork/rewind + 计划落盘 | `internal/session` `internal/plan` | `TestResumeDoesNotReplayCompletedSteps`：不重放已完成 step |
| P0 | 工具契约（schema / 截断 / artifact） | `internal/tool` | `TestOversizedOutputGoesToArtifact` |
| P0 | 前缀缓存不被白打穿 | `internal/compact` | `TestPrefixStableWithoutPressure`：`min_prefix_hit ≥ 0.95` |
| P1 | 生命周期钩子 | `internal/hook` | `TestHookBlocksDangerousCommand`：`rm -rf` 被确定性拦下，理由写进 `tool_denied` |
| P1 | 子 agent 隔离 + summary-only | `internal/subagent` | `TestSubagentIsolatedSummaryOnly`：原始观测不进主上下文、子 agent 不能代确认 R3、白名单外工具不可用 |
| P1 | 耦合任务不并行 | `internal/subagent` | `TestCoupledTasksNotParallelized`：共享写入目标一律串行 |
| P1 | 计划模式 | `internal/loop` | `TestPlanModeBlocksThenAllows`：写操作先被拦、批准后同一 run 才执行 |
| P1 | 计划模式约束子 agent | `internal/loop` | `TestPlanModeConstrainsSubagent`：不能借子 agent 绕过审批 |
| P1 | 技能渐进披露 | `internal/skill` | `TestSkillProgressiveDisclosure`：目录常驻一行、正文按需、超预算最老的先掉并下车 |
| P1 | 分层记忆 | `internal/memory` | `TestMemoryLayersSurviveCompaction`：user→project→session 顺序 + 压缩后仍存活 |

P2 追加：

| 档 | 能力 | 实现 | 闸门 |
|---|---|---|---|
| P2 | 沙箱 argv 结构 | `internal/sandbox` | `TestSandboxArgvStructure`：根只读、工作区按模式、拒绝路径后挂覆盖、默认断网、环境清空 |
| P2 | 命令筛选（第三层兜底） | `internal/sandbox.Screen` | `TestSandboxScreensDangerousCommands`：12 条危险命令逐条命中规则，6 条正常命令不被误伤 |
| P2 | 不可用即拒绝 | `internal/sandbox.ShellTool` | `TestSandboxNeverSilentlyRunsUnsandboxed`：没 bwrap 时一个进程都不许起；显式允许降级必须自曝 `degraded` |
| P2 | 端到端 exec 通路 | `sandbox.ExecRunner` | `TestSandboxExecPathWithStubBwrap`：替身 bwrap 证明 argv / env / 输出解析 |
| P2 | 拒绝可见性 | `internal/loop` + `tool.Denied` | `TestSandboxDenialVisibleToModel`：被筛掉的命令记 `tool_denied` 而非 `tool_result`，理由进模型上下文 |
| P2 | 真实隔离 | `sandbox.ExecRunner` | `TestSandboxRealIsolationWhenAvailable`：工作区可写、区外不可写、`.env` 读不到；**没装 bwrap 时跳过并打印原因**，不假装通过 |
| P2 | 行为骨架基准 | `internal/eval` | `TestReplayPinsDecisionSequence`：计划模式的 17 步决策序列被钉住 |
| P2 | 基准能抓漂移 | `internal/eval.Diff` | `TestReplayCatchesBehaviorDrift`：少一步 / 换 effect / 多一行都被指到具体行号 |
| P2 | 无基准不通过 | `internal/eval.Compare` | `TestReplayRequiresGolden`：缺文件或空文件都报错 |

**32 道闸门：32 通过，0 跳过**，含 `go test -race`。真实内核隔离已在装了 bwrap 的宿主上真跑（此前一直按条件跳过）。

装 bwrap 不需要 root：`scripts/install-bwrap.sh` 会按宿主 glibc 选一个真能跑的版本、解包到 `~/opt/bwrap`、再按真实 argv 自检。

### P2.5 筛选 · 排序 · 校验（每条同样有闸门）

| 档 | 能力 | 实现 | 闸门 |
| --- | --- | --- | --- |
| 校验 | 命令风险分析改走语法树 | `internal/shellq` | `TestScreenResistsShellTricks`：13 条正则拦不住的绕过写法全部命中，3 条"字符串里有危险词"的正常命令不被误伤 |
| 筛选 | 工具候选收敛 | `internal/toolret` | `TestToolRetrievalKeepsTheRightTool`：24 个工具 × 14 句人话，recall@5 门槛 0.95 |
| 筛选 | 核心工具永不缺席 | `internal/toolret` | `TestToolRetrievalAlwaysIncludesCore`：空/乱 query 也只给核心工具，不会让模型手里没工具 |
| 筛选 | 收敛真省预算且可复现 | `internal/toolret` | `TestToolRetrievalSavesBudgetDeterministically`：省下的 token 必须 > 0，两次结果逐条一致 |
| 筛选 | 接进 loop | `internal/loop` | `TestLoopNarrowsSchemasPerTurn`：每步 schema ≤ k，`model_request` 里同时记 `schemas` 与 `schemas_all` |
| 排序 | 地图回答"从哪看起" | `internal/repomap` | `TestRepoMapAnswersWhereToStart`：4 个概念名 + 标识符的 query 目标文件进 top5，预算守住、两次渲染逐字节一致 |
| 排序 | 坏文件不带崩地图 | `internal/repomap` | `TestRepoMapToleratesBrokenFile`：语法错的文件被跳过，其余照常出图 |

### 权限（三条，2027-01-02 补齐 bwrap 后新增）

| 能力 | 实现 | 闸门 |
| --- | --- | --- |
| 网关决策矩阵 | `internal/policy` | `TestPermissionGateMatrix`：风险档 × 规则 × 会话授权 × 原话 共 14 格，含 deny 先于 allow、授权不豁免 R3、确认卡三要素 |
| 三档模式真实行为 | `internal/sandbox` | `TestSandboxRealModeMatrix`：read-only / workspace-write / full-access / 密钥与环境 / 断网与开网，真起容器 |
| 拒绝分流 | `internal/loop` | `TestSandboxRealDenialIsNotAFailure`：真沙箱里被拦的命令恰好 1 次 `tool_denied`、0 次 `tool_result`，理由进上下文，run 不崩 |

## 关键设计决定（每条都对应一个实测踩过的坑）

- **事件是唯一事实来源**：loop 只产出结构化事件，TUI/手机/语音/穿戴都是订阅者；订阅者慢就丢自己的事件，绝不阻塞 loop。
- **权限求值顺序即安全不变量**：`deny → R3 强确认 → 会话授权(R0–R2) → allow → 风险默认`。改这个顺序等于改信任模型。
- **R3 没有原话就拒绝**：确认卡里必须出现"将要说出去的那句话"，否则不弹卡、直接 deny——挡住"模型自编一句代替用户承诺"。
- **钩子先于模型，规则先于钩子**：`pre_tool` 是规则之外的第二道确定性拦截，且钩子自己报错按阻断处理（宁可停下，不带着不确定状态继续）。
- **`post_tool` 钩子的注入必须在落 `tool_result` 之前**：否则轨迹里记的不是模型真正看到的东西（这条是被闸门抓出来的）。
- **子 agent 拿不到 approver**：只有 `policy` 被继承，会话授权不继承，审批人传 `nil`——子 agent 试图 R2/R3 一律走"超时默认拒绝"。
- **子 agent 只回 summary，且回传有 token 上限**：`summary_tokens` 默认 120；截断按 `(tokens-1)*4` rune 算，因为 `EstTokens` 自带 `+1` 开销。
- **耦合任务禁止并行**：`ShouldParallelize` 用写入目标交集判定，不靠提示词请求模型"你看着办"。
- **记忆和计划每步从磁盘重取**：压缩会吃掉对话里的东西，文件不会；用户手改记忆立刻生效。
- **技能被预算挤掉就必须从上下文下车**：留在历史里等于骗模型"我还有这个能力"。
- **已有摘要无条件带下去**：二次折叠若把上一轮摘要当噪声丢掉，早期"决定"会被静默吃掉。
- **L3 只在有压力时动**：没有压力就合并消息，等于白打穿 prompt 前缀缓存。
- **会话授权不跨进程继承**：resume / fork 一律 `ClearSession()`。
- **沙箱挂载顺序是有语义的**：先 `--ro-bind / /` 铺只读根，再按模式开工作区，最后用 `--tmpfs` / `/dev/null` 盖住 `.env`、`.git`、`~/.ssh`。bwrap 后挂覆盖先挂，顺序写反等于把密钥又放回来。
- **沙箱 argv[0] 必须是 `bwrap` 本体**：只拼 flags 会让 `exec` 把第一个 flag 当程序名（这条是被闸门抓出来的）。
- **`--clearenv` 只清内层**：bwrap 自己那份环境仍挂着父进程变量，所以外层也要收敛成白名单，让凭据不出现在这条进程树里。
- **隔离能力必须探测，不能假设**：`--proc` 在容器里常常 EPERM，写死就是"一个进程都起不来"。`Detect()` 会用**与真实执行完全相同的 argv**起一次最小容器，失败才退化为 `--bind /proc /proc`。三条被闸门抓出来的坑：探测没用真实 argv（误报可用）、多追加了一个 `--`（永远失败）、拿 `/tmp` 当探测工作区（撞上 `--tmpfs /tmp`）。
- **规则里的 `/etc/**` 必须真的拦住 `/etc/passwd`**：原来是字面前缀匹配，`**` 一条都拦不住——写规则的人以为护住了整个目录，实际零覆盖，比不写更危险。现在按目录边界归一。
- **探测进程也要收环境**：它不需要任何凭据，父进程 token 不该出现在这条进程树里。
- **沙箱不可用默认拒绝，不静默降级**：静默裸跑等于让"以为有沙箱"变成最危险的状态。只有显式 `AllowUnsandboxed` 才降级，且结果必须带 `degraded=true`。
- **"拒绝执行"与"执行失败"必须分流**：`tool.Denied` 走 `tool_denied`（拦截卡片），普通 error 走 `tool_result`（失败结果）。混在一起，回放时会得出"当时是跑了但报错"的错误结论。
- **拒绝理由必须进模型上下文**：只落轨迹不告诉模型，它会原地重试同一条命令，三次就撞上"连续失败"阈值。
- **行为骨架只留决策，不留内容**：token 数、时间戳、输出正文会自然漂移，进 golden 只会让它天天空转。
- **命令风险不能靠字符串匹配判定**：`X=/; rm -rf "$X"`、`$(...)`、`xargs`、`sh -c` 这类写法正则一律看不见。所以先词法、再展开、再分析命令树；`:` fork bomb 因为词法层括号不闭合，仍在原文层用正则兜一道。
- **"拒绝"要看语法树，不能看子串**：`git commit -m "rm -rf / 是这次修的 bug"` 是正常命令。按子串判会误杀，按命令树判不会。
- **检索能不能用，取决于工具描述写没写成用户的话**：同一套算法、同一句 query，描述写"CreateEvent(title,start)"就匹配不上"明天下午三点加个会"。所以"描述按意图写 + 别名收同义说法"是契约要求，`internal/toolret` 的单测专门把这一点钉住。
- **候选收敛只收敛，不替模型选**：算法只决定"这轮摆哪几个工具出来"，用不用、用哪个仍由模型决定。反过来做就多了一个真相源，且无法验收。
- **地图排序必须同时看结构和命中**：只按中心度排，`loop.go` 会永远压住新写的模块；只按命中排，会丢"改这里得先看谁调用"。另外源码 1.0 / 测试 0.4 / 文档 0.3 的角色权重是必需的，否则任何在注释里引用了原话的测试文件都会排到实现前面。
- **地图只给路径和符号，不给代码**：它的作用是"知道去哪儿看"，不是把仓库塞进上下文。

## 跑起来

```bash
go test ./...            # 单元 + 32 道验收闸门
go test -race ./...
make demo-all            # 三条端到端链路，每条都过 Python 格式基准

# P0：基本 run
go run ./cmd/harnessctl run --root /tmp/hstate --prompt "看看目录"
go run ./cmd/harnessctl replay --root /tmp/hstate --run <runID>
go run ./cmd/harnessctl fork   --root /tmp/hstate --run <runID> --at 4
go run ./cmd/harnessctl rewind --root /tmp/hstate --run <runID> --to 4
go run ./cmd/harnessctl resume --root /tmp/hstate --run <runID>

# P1：计划模式 + 钩子 + 技能 + 记忆（脚本 p1：写计划 → 请批准 → 才执行）
go run ./cmd/harnessctl run --root /tmp/hstate-p1 --script p1 \
  --plan-mode --hooks --yes --skills ./skills --memory ./memory --prompt "整理工作目录"

# P1：技能披露 + 子 agent（脚本 p2：加载技能 → 派 scout → 只收摘要）
go run ./cmd/harnessctl run --root /tmp/hstate-p2 --script p2 --skills ./skills --prompt "侦察目录"

# P2：沙箱（本机没 bwrap 时会拒绝执行 —— 退出码 3，这就是被验证的行为）
go run ./cmd/harnessctl sandbox --cmd "ls"
go run ./cmd/harnessctl sandbox --cmd "rm -rf /"          # 被命令筛选拦下
go run ./cmd/harnessctl sandbox --cmd "echo hi" --unsafe # 显式降级，结果自曝 degraded

# P2：行为骨架基准（先 --write 生成，之后每次改动都必须过这一关）
go run ./cmd/harnessctl eval --root /tmp/hstate-p1 --run p1-plan --write
go run ./cmd/harnessctl eval --root /tmp/hstate-p1 --run p1-plan

# Python 侧格式基准（双实现：Go 负责跑，Python 负责判格式与安全不变量）
python3 tools/validate_events.py /tmp/hstate-p2/sessions/*/*.jsonl
```

`--yes` 只是演示用的自动批准；真实 Butler 里这一层是确认卡，无人应答即"超时默认拒绝"。
接真实模型只需实现 `loop.Model` 的 `Next(ctx, Request) (Action, error)`；子 agent 模型用 `SetChildModel` 注入。

## 目录

```
internal/event      事件类型 + hash 链 + 进程内总线（订阅者慢就丢自己的事件）
internal/session    追加式 jsonl、resume / fork / rewind
internal/compact    五层压缩管线 + prompt 前缀命中率度量
internal/policy     deny-first 权限门、四档风险、确认卡
internal/tool       工具契约、结果截断、artifact 存储、内置工具
internal/plan       计划文件（压缩后从磁盘重读）
internal/hook       生命周期钩子（session_start / pre_tool / post_tool / pre_compact / stop）
internal/subagent   子 agent 契约、回传上限、并行判据
internal/skill      SKILL.md frontmatter 解析、目录常驻、共享预算
internal/memory     三层记忆文件（user / project / session）
internal/sandbox    bwrap 沙箱：argv 构造、命令筛选、能力探测（proc 退化）、拒绝类型
internal/eval       行为骨架（replay）与 golden 基准比对
internal/shellq     shell 词法 + 变量/命令替换展开 + 命令树 + 风险分析
internal/toolret    工具候选收敛（BM25 + 中文单双字 + 别名 + 核心工具常驻）
internal/repomap    仓库地图（import 图 + 个性化 PageRank + token 预算渲染）
internal/loop       Agent Loop 状态机、控制类工具、子 run 派生、崩溃恢复
cmd/harnessctl      CLI（run / replay / resume / fork / rewind / list / sandbox / eval / tools / map）
scripts/install-bwrap.sh  无 root 补齐 bwrap（按宿主 glibc 选版本，装完自检）
tools/validate_events.py  Python 格式与不变量基准
```

控制类工具（`plan.write` / `plan.approve` / `skill.load` / `task.run` / `task.batch`）由 loop 直接处理，
因为它们需要 run 级状态（计划模式开关、审批人、子 agent 模型），放进通用注册表会让工具层反向依赖策略层。

## 明确没做的（P2 剩余 + P3）

- **自改进闭环**：诊断 → 改 harness → 过 eval → 上线/回滚。已有 eval 这一环，但"自动改 harness"本身没有可靠做法，先不写。
- **资源限制**：CPU / 内存 / 进程数需要 cgroup v2，`bwrap` 不管这些；当前只有命令超时，没有内存上限。
- **域名白名单**：`bwrap` 只能整块给/不给网络。要"只许访问某域名"只能靠出网代理，本层不提供，也不假装提供。
- **seccomp 系统调用过滤**：`bwrap` 不做，需另写 BPF 策略；对"跑不可信代码"来说是下一步必须补的。
- 真实隔离只在装了 bwrap 且允许非特权 userns 的宿主上成立；本仓库在无 bwrap 环境下**会拒绝执行**而不是降级。
- 多模型路由、真实 provider 适配、TUI 渲染层——这些是网关与界面的活，不该长在 loop 里。

## 发布到 GitHub

仓库已初始化好（`main` + tag `v0.1.0`），只差凭据。一条命令完成建仓与推送：

```bash
GITHUB_TOKEN=ghp_xxx scripts/publish-github.sh --repo 你的用户名/butler-harness
# 私有仓库加 --private
```

脚本会先跑 `go test ./...`，**测试不通过就拒绝推送**；再校验 token，最后建仓库并推 `main` 与 tag。
token 只通过 stdin / 单次 `http.extraheader` 使用，不进 `.git/config`。

token 权限要求：

| 类型 | 勾选项 |
|---|---|
| classic PAT | `repo` |
| fine-grained PAT | `Administration: Read and write`（建仓库）+ `Contents: Read and write`（推送） |

不想用脚本也可以手推：

```bash
git remote add origin https://github.com/你的用户名/butler-harness.git
git push -u origin main && git push origin --tags
```

## 接到 Butler 上时的三个注意点

1. `internal/tool.Builtins` 是 fixture，真实工具要逐条补 `Risk` 与 `MaxOutputBytes`；风险档按"外部副作用可撤销性"排，不按文件路径排。
2. 穿戴节点那条链路要额外校 `Budget.UplinkBytes`（双预算）；端侧不要跑沙箱，用能力裁剪（只暴露 R0/R1）代替。
3. 子 agent 的默认工具集是"未显式授权时只给 R0"，别为了方便改成"继承父的全部工具"——那等于把隔离作废。
