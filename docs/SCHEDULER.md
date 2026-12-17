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

`butler/core/agent_runtime/cron_tools.py` 注册七个工具（与记忆工具同批加载）：

| 工具 | 作用 |
| --- | --- |
| `schedule_create` | 新建：名称 + 指令 + 时间规则 + 运行模式 + 通知偏好 |
| `schedule_list` | 列出任务（计划、下次时间、上次状态） |
| `schedule_get` | 看单个任务的完整配置与最近运行 |
| `schedule_update` | 改指令 / 时间 / 模式 / 会话 / 通知 |
| `schedule_control` | 暂停、恢复、删除 |
| `schedule_run_now` | 立即执行一次 |
| `schedule_runs` | 读运行记录（状态、耗时、输出摘要、会话） |

参数错误会返回稳定的 `code`（如 `cron_field_count`、`bad_time`、`bad_weekday`），
模型可据此自我修正。

## 接入真实执行

默认 `EventBusExecutor` 只发 `cron:<id>` 与 `schedule_run` 事件（兼容旧版语义）。
把 Agent 跑起来由宿主注入：

```python
from butler.core.cron import set_executor
from butler.core.cron.runner import ExecResult

def my_executor(task, run) -> ExecResult:
    # mode=continue: 在 task.session_id 里接着聊
    # mode=new:      新建会话，用 task.model / task.workdir
    reply = run_agent(task.prompt, session_id=task.session_id, model=task.model)
    return ExecResult(output=reply, session_id=used_session_id, changed=True)

set_executor(my_executor)
```

`ButlerRuntime` 启动时会挂一个每分钟的 `schedule_tick` 作业，并在 `start()`
时执行一次启动补跑；两处都有异常兜底，不会拖垮主服务。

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
- 默认执行器不真的调用模型；不注入 `executor` 时任务会被标记完成但输出为空，
  这是刻意的——宁可留空，也不假装跑过。
