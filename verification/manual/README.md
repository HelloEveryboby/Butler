# 人工验收脚本（不参与 CI）

这里的脚本**不是自动化测试**：没有任何断言，跑完只是把截图存到 `verification/screenshots/`，
需要人眼看图判断。CI 不执行它们，`pytest verification/` 也不会收集它们。

## 为什么单独放

以前它们和 `test_*.py` 混在 `verification/` 根目录，文件名又是 `verify_*`，
很容易被当成"有 14 个验证脚本在守着 UI"，实际上它们永远不会失败。
放到单独目录是为了让 `verification/` 下只剩下会红的东西。

## 依赖

```bash
pip install playwright
playwright install chromium
```

## 怎么跑

必须在仓库根目录执行（脚本用 `os.getcwd()` 拼 `file://` 路径）：

```bash
cd <repo root>
python verification/manual/verify_ui.py
```

截图统一落在 `verification/screenshots/`。

## 脚本清单

| 脚本 | 看什么 |
|---|---|
| `verify_ui.py` | 聊天/终端/工作区三个视图能切换 |
| `verify_ui_v2.py` | V2 五屏（今日/对话/活动/记忆/账单）布局 |
| `verify_toggle.py` | 侧边栏折叠与刷新后保持 |
| `verify_bg.py` | 背景图渲染 |
| `verify_modal.py` | 弹窗层级与遮罩 |
| `verify_notifier.py` | 通知气泡样式 |
| `verify_pixel_pet.py` | 像素宠物动画帧 |
| `verify_media_ui.py` | 音乐播放器界面 |
| `verify_downloader.py` | 下载任务卡片 |
| `verify_document_studio.py` | 文档工坊面板 |
| `verify_interface_mode.py` | 接口模式切换 |
| `verify_memos_v2.py` | 备忘录 v2 列表 |
| `verify_pm_enhancements.py` | 项目管理增强项 |
| `run_notifier_verification.py` | 启动真实 Butler 进程后验证通知链路（不走 Playwright，需本机环境齐全） |

## 要断言就写进 verification/

如果某个脚本里的检查可以变成断言（元素存在、文本匹配、状态值正确），
把它写成 `verification/test_*.py`，交给 CI。人工脚本只留"必须人眼看"的部分。
