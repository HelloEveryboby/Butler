# 手机无障碍控制（「天翼云屏」这条链路）

用户原话：**手机上的「天翼云屏」→ 远程控制 Butler 控制程序 → 控制件机软件 → 反馈 / 修改 →
信息回传 Butler 与 M35**，其中「天翼云屏」指**通过手机无障碍功能进行控制**。

所以这条链路里，Butler 要操作的对象是"手机这块屏"：读屏节点、模拟点击、输入文本。
手机上没有 root、没有 ADB 的前提下，能做到"看得见 + 点得着"的官方通道只有无障碍服务；
投屏 / 云桌面只能看，点不了。

```
M35（语音 / 按键）
   └─→ Butler：control_bridge（命令白名单 + HMAC + seq 拒重放）
          └─→ POST /control/phone.ui.<action>
                 └─→ 手机无障碍落地端（读屏 / dispatchGesture / ACTION_SET_TEXT）
                        └─→ 结果回传 Butler → 再回传 M35
```

## 协议

请求体是一段 JSON，`action` 决定其余字段：

```json
{"action": "tap",  "selector": {"text": "发送"}}
{"action": "tap",  "x": 0.5, "y": 0.82}
{"action": "type", "text": "明天八点提醒我"}
{"action": "read", "selector": {"id": "com.example:id/title"}}
{"action": "swipe","x": 0.5, "y": 0.8, "x2": 0.5, "y2": 0.2, "duration_ms": 300}
```

支持的 10 个动作：`tap` `long_press` `swipe` `type` `back` `home` `recents` `read` `find` `wait`。

回传：

```json
{"action": "tap", "result": {"ok": true, "found": true, "bounds": [0.42, 0.79, 0.58, 0.85]}}
```

## 校验层做了什么（已实现）

`butler/core/remote/ui_command.py`，16 条单测。

| 规则 | 原因 |
| --- | --- |
| 动作白名单 | 不转发 shell / 任意 Intent |
| 坐标必须是 0–1 归一化 | 像素坐标在不同分辨率下会点错位置，1080p 的 540 在 2K 屏上是左边三分之一 |
| `tap` / `long_press` 必须有 selector 或坐标 | 防止"无目标点击"变成乱点 |
| 输入文本禁含密码 / 验证码 / 支付 / 转账 / 银行卡 / 身份证 | 远端永远不该拿到这些 |
| 文本 ≤ 500 字、手势 ≤ 10 s、等待 ≤ 30 s | 封住长按按出系统菜单、长文本卡死 |
| 敏感包直接拒（系统设置、权限管理、支付宝、银联） | 不让 Agent 自己给自己开权限 |
| 异常只回 `handler_failed` | 不把内部信息漏给远端 |

桥侧签名沿用 M35 那套：`Authorization: BTL <client>:<seq>:<hmac>`，
签名串 `METHOD\nPATH\nCLIENT\nSEQ\nSHA256(body)[:16]`，seq 严格递增。

## 落地端三种选择

| 方式 | 工作量 | 适合 |
| --- | --- | --- |
| **AutoX.js / Auto.js 脚本** | 最小，约 60 行：起个 HTTP 服务，把 JSON 翻成 `click(text)` / `setText()` / `gesture()` | 先验证整条链路通不通 |
| Tasker + AutoInput | 无代码，但配置繁琐、调试差 | 不想装脚本引擎 |
| **原生 Kotlin App**（AccessibilityService + 前台服务 + 局域网 HTTP） | 大，但可控、能常驻、能做会话开关 | 产品化收口 |

建议：先用 AutoX.js 跑通"说一句话 → 手机点一下"，确认时延和成功率可接受，再决定要不要写原生 App。

## 风险与限制（必须先知道）

1. **无障碍权限等于手机被接管**。它能读到聊天记录、短信、验证码，也能点支付确认。所以远端控制必须
   配"会话开关"：悬浮窗倒计时（比如 120 秒），到点自动关服务，而不是一直开着。
2. **屏幕原文不要落库**。`read` 的结果建议只存摘要（命中/未命中、关键节点文本），完整节点树留在手机侧，
   否则记忆系统会把你的聊天记录一起吃进去。
3. **权限要用户手动开**：设置 → 无障碍 → 打开对应服务，无法静默授予。国产 ROM 还会杀后台，
   需要自启动白名单 + 前台服务 + 电池优化白名单，否则"点了没反应"多半是被杀了。
4. **上架限制**：Google Play 对无障碍权限有明确政策，仅允许辅助功能用途；侧载自用没问题，上架会被拒。
5. **拿不到真截图**：无障碍只能读节点树；`takeScreenshot`（API 30+）在部分 ROM 上受限，
   要视觉反馈得另开 MediaProjection 一条通道。
6. **时序不可靠**：点击后界面刷新是异步的，用 `wait` / `find` 轮询，别写死 `sleep`。

## 现状

* Butler 侧：10 条命令已登记进 `control_bridge.DEFAULT_COMMANDS`，`PhoneUiProxy.bind(bridge)`
  接上 `transport` 即可用；没注入 transport 前调用返回 501（`not_wired`）。
* 手机侧：**还没有落地端**。这一步需要选定 AutoX.js 或原生 App 才能接着做。
