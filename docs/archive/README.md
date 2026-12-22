# 归档文档（Archive）

这里放**不再维护、但仍有参考价值**的文档。原则：

- 不删：它们记录了「当时为什么这么做」，排查老问题时有用。
- 不再更新：正文里的命令、路径、截图可能已经失效，**以现行文档为准**。
- 每篇开头有一行状态注记（归档日期 + 被谁取代），找不到就问 `docs/index.md`。

| 文档 | 是什么 | 归档原因 |
| :--- | :--- | :--- |
| [frontend-modern-ui.md](./frontend-modern-ui.md) | Butler 3.0「空间矩阵」Web UI（2×2 3D 变换） | 界面已换成「安静的管家」视觉 + 面板 V1/V2；原截图已不在仓库 |
| [ui-upgrade-preview.md](./ui-upgrade-preview.md) | 矩阵 UI 的英文宣传页 | 同上，且为宣传稿而非说明 |
| [input-classification.md](./input-classification.md) | 早期「GUI 输入 / 命令行输入 / 斜杠指令」分类 | 已改为 LLM 原生 tool calling 循环，不再有意图分类派发；见 `../agent-runtime.md` |

> 三篇里的图片链接指向 `assets/ui_2_0/*`，这些截图已经不在了；正文改为文字说明，避免点开就是 404。
