# 定时任务（Scheduler）

把一段任务指令存下来，到点自己跑：可以继续当前会话，也可以每次开新会话。
入口是内置工具与自然语言（"每个工作日上午 9 点审查这个项目"），不需要额外装技能。

实现位于 `butler/core/cron/`，由四层组成：

| 文件 | 职责 |
| --- | --- |
| `schedule.py` | 计划模型：一次 / 每 N 分钟 / 每 N 小时 / 每天 / 工作日 / 每周 / 每月 / 五段 Cron，自带时区 |
| `store.py` | SQLite 持久化：`schedule_tasks`（计划）+ `schedule_runs`（每次执行记录） |
| `runner.py` | 执行器：到期判断、错过补跑、会话忙延后、超时收尾、下次时间推进 |
| `notify.py` | 四档通知偏好：重要更新 / 每次运行结束 / 仅失败 / 关闭 |

## 与桌面端定时任务功能对照

| 能力 | Butler 落点 |
| --- | --- |
| 自然语言创建（说任务+时间） | Agent 调用 `schedule_create` |
| 内置 `/schedule` 命令 | 内置工具组，无需安装技能（`/schedule 查看定时任务` ≈ 直接问 Agent） |
| 任务卡片 / 侧栏时钟 / 删除菜单 | 宿主 UI 职责；数据由 `schedule_list` / `schedule_get` 提供 |
| 名称、描述、任务指令 | 三个独立字段，指令原样存进 `prompt` |
| 一次 / 每 N 分钟 / 每 N 小时 / 每天 / 工作日 / 每周 / 每月 / 五段 Cron | 全部支持（`schedule_create` 的 `kind`） |
| 一次性填日期时间时区；周期也按保存时区算 | `timezone` 字段（默认 `Asia/Shanghai`），所有计算在任务时区内完成 |
| 继续已有会话 / 每次新会话 / 独立任务 | `mode` = `continue` / `new` / `standalone` |
| 会话忙则延后 | 延后 60 秒并记一条 `deferred`，不污染"上次状态" |
| 错过只补跑一次，周期不重放 | `startup_catch_up()`；`missed_count` 记录错过次数 |
| 旧的独立 Cron 任务保持原行为 | 旧 `cron_scheduler` 未改动，二者并存 |
| 运行中 / 已完成 / 失败 / 超时 + 耗时 | `schedule_runs.status` + `duration_ms` |
| 输出摘要、完整对话 | `output` 字段保留全文，摘要按需截断；`session_id` 用于跳转 |
| 立即执行（真跑，不是预览） | `schedule_run_now` |
| 通知四档 | `notify_policy`：`important` / `every` / `failures` / `off` |
| 暂停 / 恢复 | `schedule_control` action=`pause` / `resume` |
| 删除后保留记录 | 软删除，`schedule_runs` 不删 |
| 结果不靠猜 | 所有回答读 `schedule_runs`；没有记录就说没有记录 |

## 时间规则

八种 `kind`：

```
once             at=2026-12-18 09:00          （一次性，跑完自动停）
every_minutes    minutes=30
every_hours      hours=2
daily            at=09:00
weekdays         at=09:00                      （周一至周五）
weekly           weekdays=[0,2], at=18:30       （0=周一 … 6=周日）
monthly          day=1, at=08:00
cron             expr="0 9 * * 1-5"
```

五段 Cron 支持 `*`、`*/n`、`a-b`、`a-b/n`、`a,b`，星期可写 `0` 或 `7` 表示周日。
日与星期同时受限时按 Vixie cron 的"或"关系匹配（任一命中即触发）。
每月 31 日在没有 31 号的月份会跳过，不会挪到 1 号。

时区：候选时间先按任务时区落地再取绝对时刻，所以跨夏令时的"每天 09:00"
仍然是当地 09:00，而不是固定 UTC 偏移。时间要写成 `HH:MM`；一次性任务的
`at` 支持 `2026-12-18 09:00` 或 ISO8601（带偏移时以偏移为准）。

## 执行语义

1. **本机执行**：需要应用在跑、电脑唤醒；没跑就是没跑，`schedule_runs` 不会伪造。
2. **错过只补一次**：`startup_catch_up()` 在恢复运行时把每个到期任务各跑一次，
   并把离线期间错过的次数写进 `missed`。周期任务不重放每个周期，避免连续轰炸。
3. **会话忙就延后**：`mode=continue` 且目标会话正忙时，推迟 `defer_seconds`
   （默认 60s），记 `deferred`，`deferrals` 计数 +1。
4. **立即执行等于真跑**：`schedule_run_now` 与自动触发产生同样的副作用，不是预览。

超时：`SchedulerRunner.tick()` 每轮先 `sweep_stale()`，把超过 `timeout_seconds`
（默认 1800s）还挂在"运行中"的记录收尾成 `timeout`，日志不会永远显示正在跑。

## 通知偏好

| 值 | 行为 |
| --- | --- |
| `important`（默认） | 有意义的变化、完成、失败、需要你处理才通知；无变化巡检静默 |
| `every` | 每次结束都通知，包括失败 |
| `failures` | 只在失败或超时时通知 |
| `off` | 不发通知，结果仍可在会话与日志里查看 |

判断逻辑在 `notify.should_notify()`：失败/超时前三档都通知；完成时 `important`
只在 `changed` 为真（或执行器没给判断）时通知；`deferred` 属于延后，不算结果，
一律不通知。通道用 `notify_channel`（`desktop` / `im`），投递由宿主完成，
或通过 `on_notify` 回调接。

## 工具

`butler/core/agent_runtime/cron_tools.py` 注册九个工具（与记忆工具同批加载）：

| 工具 | 作用 |
| --- | --- |
| `schedule_create` | 新建：名称 + 指令 + 时间规则 + 运行模式 + 通知偏好 |
| `schedule_list` | 列出任务（计划、下次时间、上次状态） |
| `schedule_get` | 看单个任务的完整配置与最近运行 |
| `schedule_update` | 改指令 / 时间 / 模式 / 会话 / 通知 |
| `schedule_control` | 暂停、恢复、删除 |
| `schedule_run_now` | 立即执行一次 |
| `schedule_runs` | 读运行记录（状态、耗时、输出摘要、证据、会话） |
| `schedule_state` | 跨次记忆：get / set / list / delete，执行型任务靠它做幂等 |
| `schedule_recipe` | 固定步骤：get / clear / enable / disable / expect |

参数错误会返回稳定的 `code`（如 `cron_field_count`、`bad_time`、`bad_weekday`），
模型可据此自我修正。

## 接入真实执行（默认已接）

到期任务和「立即执行」默认就真的跑一轮 Agent，不是只发事件：

```text
schedule_tick / run_now
  └─ SchedulerRunner.fire
       └─ AgentTaskExecutor（butler/core/cron/agent_executor.py）
            └─ Agent.run_task(prompt[, session_id, resume])
                 └─ AgentRuntime：计划 → 工具 → 回复
```

- **模式映射**：`continue` 且有 `session_id` → `run_task(prompt, session_id, resume=True)`；
  `new` / `standalone` 或没有会话 → `run_task(prompt)`，结束后把新会话写回运行记录。
- **工作目录**：`task.workdir` 会作为 `workspace_root` 传给 Agent。
- **状态映射**：`run_task` 返回 `completed → done`，`incomplete → failed`（错误里写明
  `未收敛（stop_reason，N 轮）`），异常 → `failed`（带异常文本）。
- **超时**：默认 1800s。超时先 `runtime.request_cancel()` 再记 `timeout`；
  Python 杀不掉线程，所以是"取消 + 记账"，不是硬杀。
- **权限**：在 Agent 原有的 `_auto_confirm` 判断之上再叠 `agent.schedule_auto_confirm`
  （默认 true）。设成 false 时，无人值守的定时任务会把 Agent 自动放行降级为逐个确认，
  也就是说需要确认的工具会卡住而不是偷偷执行——宁可停下，不悄悄提权。

配置项（`config/config.yaml`）：

| key | 默认 | 作用 |
| --- | --- | --- |
| `agent.schedule_executor` | `agent` | `event` 退回只发事件（旧语义），`agent` 真跑 |
| `agent.schedule_auto_confirm` | `true` | 定时任务里的工具是否沿用 Agent 的自动确认 |
| `agent.schedule_timeout` | —— | 未单独读取；超时由 runner 的 `timeout_seconds` 控制 |

要自定义执行器仍然可以 `set_executor(my_executor)`，接口不变：

```python
from butler.core.cron import set_executor
from butler.core.cron.runner import ExecResult


def my_executor(task, run) -> ExecResult:
    reply = run_agent(task.prompt, session_id=task.session_id, model=task.model)
    return ExecResult(output=reply, session_id=used_session_id, changed=True)


set_executor(my_executor)
```

`ButlerRuntime` 启动时会挂一个每分钟的 `schedule_tick` 作业，并在 `start()`
时执行一次启动补跑；两处都有异常兜底，不会拖垮主服务。单独用 `uvicorn` 起网关做
UI 调试时不会走 `ButlerRuntime.init`，因此 `schedule_api.ensure_executor()` 会在第一次
接口调用时补装执行器（幂等）——这样控制台的「立即执行」永远是真跑，而定时到点仍靠
常驻的 `ButlerRuntime` 进程。

### 没配模型时会怎样

不会假装成功：任务到期照常触发，Agent 会在第一步就报"没有可用的 LLM 提供商"，
运行记录里是 `failed` 加原因。控制台的 `meta.executor.llm_ready` 为 false 时顶部会显示
一条提示条，避免让人点完才发现。

本地联调可以用假模型，不烧额度、不联网：

```bash
python3 scripts/dev/mock_llm_server.py 8899 &
AI_PROVIDER=custom API_BASE_URL=http://127.0.0.1:8899/v1 CUSTOM_API_KEY=stub \
  MODEL_NAME=stub-model python3 -m uvicorn butler.core.api:app --port 8777
```

## 执行型任务：到点真的把事做完

定时任务的默认语义是**执行**，不是提醒。到点时真的开一轮 Agent：能开网页、点按钮、
领东西、下单、改文件、跑命令。两个典型场景：

| 场景 | 任务指令（节选） | 需要的策略 |
| --- | --- | --- |
| 领 Steam / Epic 周免 | 去 Epic 商城把本周免费游戏逐个领到账户；领完确认页面显示「已拥有」/「已在库中」，输出领到的清单与链接 | `allow_domains=[store.epicgames.com, store.steampowered.com]`，`allow_spend=false`（默认） |
| 订外卖 | 打开外卖平台，把「公司地址 + 常点的那家」单人餐下单；下单前确认金额；输出订单号 | `allow_spend=true` + `max_spend=40`（必须显式开） |

### 浏览器：`browser` 工具

无头 Chromium，登录态持久化在 `~/.butler/browser-profile`（首次需要人工登录一次，
之后复用 cookie）。动作：`open` / `snapshot` / `click` / `fill` / `press` / `back` /
`scroll` / `wait` / `text` / `screenshot` / `tabs` / `close`。

`snapshot` 会把可点元素编号成 `e0`、`e1`…，模型按编号点击，不需要猜 CSS：

```text
可操作元素（3 个，点击用 ref）：
- e0 button '添加到库'
- e1 a '下一款' → /free-games
- e2 button '立即购买'
```

配置：

| key | 默认 | 作用 |
| --- | --- | --- |
| `agent.browser.headless` | `true` | 无头运行；排障可改 false 看窗口 |
| `agent.browser.profile_dir` | `~/.butler/browser-profile` | 登录态与 cookie |
| `agent.browser.timeout_ms` | `20000` | 单步超时 |
| `agent.browser.executable_path` | 自动探测 | Playwright 版本与浏览器不一致时指定本机 chrome |
| `agent.schedule_recipe` | `auto` | `off` = 不记录也不重放固定步骤 |

依赖单独一组，避免给不用网页的人增负担：

```bash
pip install -e ".[browser]" && python -m playwright install chromium
```

没装 Playwright 时工具会返回明确的安装命令，不会把栈抛给模型。

### 执行策略（`policy`）

随任务保存（`schedule_tasks.policy_json`），一次运行内生效，不写全局配置：

| 字段 | 默认 | 含义 |
| --- | --- | --- |
| `allow_domains` | `[]` | 只允许这些域名（含子域）；空 = 不限 |
| `deny_domains` | `[]` | 一律禁止，优先级最高 |
| `read_only` | `false` | 只读：能开、能读、能截图，不能点/输入 |
| `allow_spend` | `false` | 是否允许下单/支付/充值；**默认关** |
| `max_spend` | 空 | 单次花费上限，写进提示与记录供人核对 |
| `max_actions` | `80` | 单次运行的浏览器动作上限，防死循环刷页 |

闸门在**工具层**执行，模型绕不过去：`allow_spend=false` 时点到「支付 / 提交订单 /
立即购买」这类按钮会被拦下（「免费」「0 元」「领取」「获取」放行），本次运行落成
`needs_confirmation` 并通知人去确认——不是失败，也不是假装做完了。

### 跨次记忆：`schedule_state`

执行型任务要能记住「这周已经领过」「上次用的收货地址」。每个任务一张键值表：

```text
schedule_state(action=get, key="week")          # 任务内不需要 task_id
schedule_state(action=set, key="week", value={"claimed": ["game-a"]})
```

执行简报里会要求 Agent 开始前先查一次，避免重复下单、重复领取。它也是"幂等"的落地
方式：页面本身会显示「已在库中」，本地状态只是第二道保险。

### 固定步骤（recipe）：跑通一次，之后不用模型

执行型任务成功后，系统会把这次的浏览器动作与"成功长什么样"固化下来：

```text
v1｜2 步（open、click）｜启用｜校验 已加入库｜成功 3 / 失败 0
  1. open url=http://store.epicgames.com/free-games
  2. click text=获取
```

之后每次到点先重放这几步，**完全不调用模型**；页面读出来必须出现校验词
（例如「已加入库」「已在库中」）才算成功：

| 情况 | 行为 |
| --- | --- |
| 重放成功且校验通过 | `done`，`evidence` 记链接，几十秒内结束 |
| 某一步失败 / 校验词没出现 | `fail_count`+1，**当场退回 Agent** 重跑，输出里标注"固定步骤未命中" |
| 步骤里有花钱动作 | 策略照旧拦下，落 `needs_confirmation`，**不会**回退去绕 |
| 没存过 recipe | 直接走 Agent |

几条刻意的限制：只固化浏览器动作（`open/click/fill/press/back/scroll/wait`），
不重放 bash 与文件写入；点击优先存按钮上的**可读文字**而不是 `e0` 这种序号，页面
重排后仍能命中；没有"动作前/后的页面文本"可比对时就不存 recipe——宁可用模型，也不
留下没有成功判据的脚本。

管理指令（也可以直接问 Agent）：

```text
schedule_recipe(action=get)                       # 看步骤、校验词、成功/失败次数
schedule_recipe(action=expect, expect=["已拥有"])  # 页面文案变了，改校验词
schedule_recipe(action=disable) / (action=enable)
schedule_recipe(action=clear)                     # 退回"每次都走模型"
```

关闭整套机制：`agent.schedule_recipe: off`（配置项）。

### 运行记录里的证据

`schedule_runs.evidence` 存最终回答里出现的链接（去重、最多 12 条），`schedule_runs`
在这些结果未知时**不会**推断成功：

| 状态 | 含义 |
| --- | --- |
| `done` | 做完了，有输出与证据 |
| `needs_confirmation` | 做到"只差人点头"（例如要付款），已停下并通知 |
| `failed` | 执行失败或未收敛（撞轮次/长度上限），原因写在 `error` |
| `timeout` | 超过 `timeout_seconds`，已请求中断 |
| `deferred` | 绑定的会话正忙，延后 60s |

## Web 控制台与 HTTP 接口

除了 Agent 工具，同一套引擎还暴露了 HTTP 面，给控制台、手机 H5、外部脚本用。

### 接口

`POST /api/features/schedule/{action}`（与 git / session / computer 共用泛化分发入口）：

| action | 说明 |
| --- | --- |
| `meta` | 枚举值（计划类型、运行模式、通知偏好、通道），给表单用 |
| `list` | 任务列表（默认不含已删除） |
| `get` | 单个任务 + 最近运行 |
| `runs` | 只要运行记录 |
| `create` / `update` | 新建 / 修改（校验与 Agent 工具完全同一套） |
| `control` | `pause` / `resume` / `delete` |
| `run_now` | 立即执行一次（真跑） |

领域错误返回 `{"success": false, "error": ..., "code": ...}` 且保持 HTTP 200，
前端按 `success` 分支即可；`code` 与工具层一致（`cron_field_count`、`not_found`…）。
时间字段同时给 epoch 秒与本地时间串（`next_run` / `next_run_local`），前端不用懂时区。

### 控制台

构建产物入库在 `butler/core/system/schedule_ui/`，FastAPI 挂载为 **`/ui/schedule`**，
不装 Node 也能用。页面提供：任务表（计划 / 下次 / 上次 / 状态）、运行记录（状态、耗时、
输出摘要、会话）、立即执行（有确认框，明确提示真实副作用）、暂停 / 恢复 / 删除、
新建表单（8 种计划类型按需显示字段）。

前端代码在 `web/`：

```
web/
├── contract.json                  # Python 导出的契约（路由 + 字段 + 枚举）
├── packages/butler-client/        # 零依赖 TS 客户端（fetch 封装 + 生成类型）
│   └── src/generated.ts           # 由 contract.json 生成，不要手改
└── apps/dashboard/                # 控制台（原生 TS，无框架）
```

字段只写一次，在 Python：

```
butler/core/schedule_api.py 的 TASK_VIEW_FIELDS / RUN_VIEW_FIELDS
        │  python3 scripts/export_web_contract.py
        ▼
web/contract.json
        │  cd web && pnpm gen
        ▼
web/packages/butler-client/src/generated.ts  →  tsc 类型检查
```

`tests/unit/test_web_contract.py` 会在契约过期时失败，`test_schedule_api.py` 断言实际
返回的 key 与字段表一致 —— 两边都不会悄悄漂移。

改动与构建：

```bash
python3 scripts/export_web_contract.py     # 改了字段表才需要
cd web && pnpm install && pnpm all         # gen + typecheck + build
```

`pnpm all` 会把产物直接写进 `butler/core/system/schedule_ui/`。构建脚本会拦下
`index.html` 里的内联脚本与内联样式 —— 网关的 CSP 是 `default-src 'self'`，内联会被浏览器丢掉。

### 鉴权

`/api/features/*` 沿用网关既有策略（与 git / computer 同级），本身不额外校验 bearer；
若前面挡了鉴权层，控制台右上角可以直接填 token（存在 localStorage，只发 `Authorization` 头）。
控制台与接口同源部署时不需要填。

## 与旧调度器的关系

Butler 里现在有三套"定时"实现，职责不同，都没有互相替换：

- `butler/core/cron_scheduler.py`：固定间隔 + 事件总线（时光机心跳等内部维护任务）
- `butler/core/agent_scheduler.py`：`butler agent schedule add --every 30m` 的周期 Agent 任务
- `butler/core/cron/`：**日历语义**（工作日/每月/Cron/时区）+ 会话绑定 + 运行记录 + 通知偏好

新任务应当走第三套；前两套保持原行为，避免已有数据和脚本失效。

## 已知边界

- 任务卡片、侧栏时钟、「由定时任务触发」开篇属于前端渲染，本仓库只提供数据与状态。
- `schedule_create` 建的任务默认 `standalone`；要绑定会话必须显式给 `mode=continue`
  与 `session_id`，不会因为"从某个对话里创建"就悄悄继承权限。
- 工作目录只是"从哪里开始执行"，不是文件访问沙箱；`worktree` 只是 Git 工作副本
  隔离，同样不是权限隔离。
- 默认执行器会真的调用模型；只有显式 `agent.schedule_executor=event` 时才是"只发事件"，
  此时运行记录的输出会写"已交给事件总线执行"，不会冒充模型回复。
- 超时只能取消与记账，无法回收已经跑起来的线程；进程被杀时状态靠 `sweep_stale` 收尾。
