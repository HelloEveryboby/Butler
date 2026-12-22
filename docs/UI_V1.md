# Butler 面板 V1 —— 一个入口，五个屏幕

> 后续追加了第六屏「软件」（残留清理与隔离区还原），见 [SOFTWARE_UNINSTALL.md](./SOFTWARE_UNINSTALL.md)。
> 本文其余内容描述 V1 的五个主屏幕，仍然有效。

> 目标：把 Butler 从「一个要记命令的终端工具」变成「一件可以托付的事」。
> 本文只描述**已经能跑的实现**，不写设想。

面板地址 `http://127.0.0.1:<port>/ui/app/`，源码在 `web/apps/butler-ui/`，
静态产物入库到 `butler/core/system/ui_app/`（和既有的 `/ui/schedule` 同一个托管方式）。

---

## 一、为什么是这五个屏幕

用户在真实场景里只问五个问题，一一对应：

| 屏幕 | 用户的问题 | 界面回答什么 |
|------|------------|--------------|
| 今日 | 「今天有什么要**我**管？」 | 等你确认 / 正在做 / 今天的结果 / 接下来 |
| 对话 | 「我说一句，它到底做了什么？」 | 步骤时间线 + 内联确认 + 停止 + 历史 |
| 活动 | 「它改了我哪些文件？能不能退回去？」 | 定时任务与作业时间线、检查点 diff、撤回 |
| 记忆 | 「它记住了我什么？怎么删？」 | 搜索、逐条删除、导出 Markdown |
| 账单 | 「今天花了多少钱？花在哪？」 | 今日/本月金额、按天、按模型、按任务 |

设计约束（沿用 `docs/UI_DESIGN_SYSTEM.md` 的「安静的管家」）：纸白画布 + 墨色文字 +
**一个**深绿强调色；不用玻璃拟态、不用粒子/发光、不用 emoji 当装饰；移动端底部
Tab、桌面左侧 Rail；`default-src 'self'` 下**不写任何内联 script/style**。

---

## 二、界面上的三个「反技术员」决定

1. **首页不是聊天框，是待办。** 技术员默认「打开就能对话」，但用户打开时最想知道
   「有没有事等我」。所以 `#/today` 是默认路由，且「等你确认」永久置顶。
2. **每个「做完了」都要有证据。** 定时任务卡片展示证据条数；作业卡片给出结果摘要。
   没有证据就明写「无证据」——不假装可信。
3. **失败不许消失。** 作业结束态 `done / failed / stopped` 都会进「今天的结果」，
   用状态徽标区分，副标题里单独统计「N 件没成」。

---

## 三、接口：15 个动作，一个泛化入口

全部走既有的 `POST /api/features/ui/{action}`，请求体即动作参数：

```
bootstrap            版本、模型是否就绪、权限与确认设置、示例卡、路径、屏幕清单
today                等你确认 / 正在做 / 今天的结果 / 接下来 / 今日花费
activity             定时任务 + 网页作业 + 待确认 + 检查点轮次（默认 7 天）
activity/diff        某轮的 diff（只读）
activity/rewind      某轮回滚；默认只预览，需显式确认才执行
memory/list          经验条目 + 统计 + MEMORY.md 摘录
memory/delete        按 id 删除（库记录 + MEMORY.md 追加 [forgot] 标记）
memory/export        导出 Markdown 文本
billing              账本汇总（今日/本月/按天/按模型/按任务）+ 预算与提示
chat/start           起一个后台作业（Agent.run_task），返回 job_id
chat/poll            轮询作业状态、步骤、用量、待确认项
chat/stop            请求取消（AgentRuntime.request_cancel）
chat/history         最近的作业
approvals/list       当前挂起的确认请求
approvals/respond    批准 / 拒绝
```

契约要点：响应一律 `{"success": true, ...}`，失败为 `{"success": false, "error": ...}`；
时间戳为 epoch 秒，另给 `*_local` 便于直接显示；金额为 `{"amount": 0.0, "currency": "CNY"}`，
未定价的调用 `priced=0`，前端显示「未计价」而不是 0 元。

---

## 四、权限与确认：让「能动手」变成「可控地动手」

- `chat/start` 起作业时，会把 `AgentRuntime.config.auto_confirm_handler` 换成面板的处理器：
  只读动作（读文件、列目录等）直接放行；**危险命令直接拒绝**；其余一律入队等人在页面上点头。
  等待超过 `ui.confirm_timeout_seconds`（默认 120 秒）按**拒绝**处理，不会无限挂住。
- 配置在 `config/config.yaml` 的 `ui:` 段：
  ```yaml
  ui:
    confirm_enabled: true
    confirm_timeout_seconds: 120
    timezone: Asia/Shanghai
  ```
- 「撤回」是二次确认的：先 `activity/rewind` 预览 diff，再带 `confirm=true` 执行。

---

## 五、令牌：面板不能裸奔

`/api/features/*` 能执行命令、改文件、发起对话，所以**必须带 Bearer 令牌**。

令牌来源（优先级从高到低）：

1. 环境变量 `BUTLER_API_TOKEN`（临时调试、CI）
2. SecretVault 的 `rest_api_bearer_token`
3. 文件 `data/api_token`（权限 0600）

拿令牌只需要一条命令：

```bash
butler open            # 确保令牌存在 → 打印地址 → 打开浏览器
butler open --print     # 只打印，不开浏览器
butler open --new-token # 重新生成令牌（旧链接立即失效）
```

令牌放在 URL 片段里（`#t=...`）。片段不会发给服务端，也不会进访问日志；前端读到后
立刻把它从地址栏擦掉，只留在 `localStorage`。

> 若 `api_gateway.use_ssl` 为真，地址是 `https://` 且用的是自签证书，浏览器首次会拦一下；
> 本机使用可在 `config/config.yaml` 里关掉 `use_ssl`，或对该地址点「继续访问」。

> 注意：`/ui/schedule` 控制台走的是同一套 `/api/features/*`，所以**升级后第一次打开
> 需要先在设置里填一次令牌**（页面右上角「设置」），否则会提示连接失败。这属于预期行为。

---

## 六、构建与运行

```bash
# 前端（bun + 原生 TS，无框架）
cd web && bun run typecheck        # tsc 三包全绿
bun run scripts/build.mjs          # 同时构建 dashboard 与 panel，产物入库

# 后端
python3 -m pytest tests/test_ui_api.py -q    # 16 个用例
butler tui                                   # 起网关（含面板）
butler open                                  # 另开一个终端打开面板
```

构建脚本会检查两件事：产物里不含内联 `<script>`/`<style>`，且 index.html 只引用
`./app.js` 与 `./styles.css`——CSP 是 `default-src 'self'`，写错就整页白屏。

---

## 七、已知边界（V1 故意不做）

| 不做 | 原因 | 后续 |
|------|------|------|
| 多用户 / 账号体系 | Butler 是单机个人助手，引入账号只会增加攻击面 | 若做远程访问，先上 HTTPS + 反向代理 |
| 手机远程访问 | 需要穿透与鉴权设计，草率上线等于开放本机 | 已支持移动端布局，就差一层安全通道 |
| 推送通知 | 需要系统通知/邮件通道，本期只做页面内提示 | 复用 `NotifyPolicy` 的渠道抽象 |
| 聊天流式输出 | 轮询已能满足「看得见进度」，SSE 需处理断线重连 | 有 `AgentRuntime.events` 可直接接 SSE |
| 计价的完整覆盖 | 未命中价目表的模型 `priced=0`，界面如实标「未计价」 | 补 `price_book` 条目 |

---

## 八、文件索引

| 位置 | 作用 |
|------|------|
| `butler/core/ui_api.py` | 15 个动作的分发与数据整形 |
| `butler/core/ui_chat.py` | 后台作业管理（步骤采集、取消、超时） |
| `butler/core/ui_confirm.py` | 待确认队列（阻塞 + 超时拒绝） |
| `butler/core/usage_ledger.py` | 调用账本（SQLite，逐次计价） |
| `butler/core/api_token.py` | 令牌读取/生成（vault → env → 文件） |
| `butler/cli/open_cmd.py` | `butler open` |
| `web/apps/butler-ui/src/**` | 面板前端（五屏 + 后加的软件屏 + 路由 + 组件） |
| `tests/test_ui_api.py` | 16 个用例：计价、确认、鉴权、静态托管 |
