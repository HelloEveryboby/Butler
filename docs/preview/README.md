# Butler 网页面板 v3 终端工作台 · 界面截图

对应代码：`web/apps/butler-ui/`（构建产物在 `butler/core/system/ui_app/`），设计说明见 `docs/APPLE_DESIGN.md` 第 8 节。
截图由 `web/scripts/preview_v3.py` 生成（内置 mock 网关，1440×900，深色为主，手机为 390×844 @2x）：

```bash
python3 web/scripts/preview_v3.py            # 全部重拍
python3 web/scripts/preview_v3.py chat-live-dark today-dark   # 只拍指定场景
# 默认输出到 preview/，可用环境变量 BUTLER_PREVIEW_DIR 改输出目录（例如 docs/preview）
```

## 主界面

| 文件 | 内容 |
| --- | --- |
| `v3-chat-empty-dark.png` / `v3-chat-empty-light.png` | 默认对话页空状态：侧栏 + `> 想让它做什么？` + 三条示例 + 输入框钉底（深色 / 浅色） |
| `v3-chat-live-dark.png` / `v3-chat-live-light.png` | 对话完成态：用户消息橙线、管家回复、改动卡（看改动 / 撤回这些改动）、步骤折叠（深色 / 浅色） |
| `v3-today-dark.png` / `v3-today-light.png` | 今日页：上手清单 / 等你确认 / 正在做 / 今天的结果 / 接下来 |
| `v3-chat-mobile-dark.png`、`v3-today-mobile-light.png` | 手机 390×844：侧栏折成顶部横条（深色对话 / 浅色今日） |

## 其余分区页

| 文件 | 内容 |
| --- | --- |
| `v3-activity-dark.png` | 活动：定时任务区 + 时间线 + 改过的文件（轮次 / diff 对照） |
| `v3-memory-dark.png` | 记忆：搜索 / 导出 / 记忆列表 / MEMORY.md 摘录 |
| `v3-billing-dark.png` | 账单：今天与本月总计、预算上限、近 14 天柱线、按模型 / 按事情 / 最近 20 次 |
| `v3-software-dark.png` | 软件：已装列表 + 隔离区（还原 / 彻底删掉） |
| `v3-music-dark.png` | 音乐：`/ui/music/` 播放器嵌入槽位（截图为 mock 占位） |

## 壳层（弹层 / 抽屉）

| 文件 | 内容 |
| --- | --- |
| `v3-search-dark.png` | 全局搜索弹层（`⌘K` / `Ctrl+K`），命中分组列表 |
| `v3-notifications-dark.png` | 通知中心抽屉（待确认 / 已完成 / 失败任务） |
| `v3-profile-dark.png` / `v3-profile-light.png` | 个人中心抽屉：账号与安全、外观三档、通知开关、设备与会话 |
| `v3-help-dark.png` | 帮助中心抽屉（FAQ + 搜索 + 快捷键表） |
| `v3-about-dark.png` | 关于 Butler 抽屉（版本 / 构建 / 数据目录 / 仓库链接 / 更新日志） |
| `v3-onboarding-dark.png` / `v3-onboarding-light.png` | 首次使用引导「上手清单」弹层 |

## 异常与状态页

| 文件 | 内容 |
| --- | --- |
| `v3-connect.png` | 连接页（令牌失效 401）：填令牌 / 网关地址 / `butler open` 命令卡 |
| `v3-network.png` | 网络异常页：顶部离线条 + 连接卡片重试 |
| `v3-404-dark.png` | 未知分区 404 页：侧栏保留 7 个分区入口 + 快捷跳转 |
