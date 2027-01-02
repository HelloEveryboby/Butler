---
name: note_scan
description: 拍照/图片笔记识别：本地 OCR 优先，低置信度或不可用时切换多模态模型兜底，输出结构化 Markdown。
provides:
  - note.scan
  - note.transcribe
requires: {}
risk: low
tags: [文档, 图像, OCR, 笔记]
version: 1.0.0
keywords:
  - 笔记
  - 扫描
  - 拍照
  - 手写识别
  - OCR
  - transcription
  - note
  - scan
---

# 笔记扫描识别 (Note Scan)

把随手拍的手写笔记、纸面草稿、截图中的文字识别为结构化 Markdown，供检索与归档。

## 设计分层

- **底层识别**复用仓库已有引擎，本技能只做编排，不重复造 OCR：
  - 本地：`package.document.translate_system.ocr.OcrEngine`（PaddleOCR → pytesseract）。
  - 兜底：`butler.core.llm_providers` 的 OpenAI 兼容多模态调用，本地不可用或置信度不足时启用。
- 输出统一为 Markdown；识别结果可交给 `ai_memory` 等后续技能落盘，本技能不直接写记忆。

## 何时使用

- 用户发来一张或多张笔记/草稿/纸面照片，要求「转成文字」「识别一下」「整理成笔记」。
- 已有本地 OCR 结果潦草、错字多，需要模型再判读一次。

不适用：PDF 文字提取（走 `butler scan`）、图片修图/合成（走 photoshop-expert）、图片/视频生成（暂无后端）。

## 动作 (actions)

| action | 说明 | 参数 |
| --- | --- | --- |
| `recognize` / `run` / `transcribe` | 识别图片为 Markdown | `image` 或 `images`（路径，可多个）；`output`（可选，落盘路径）；`use_vlm_fallback`（可选，默认 true） |
| `help` | 查看用法 | — |

## 参数

- `image` / `images`：单张或多张图片路径；`images` 为列表时逐张识别后分节合并。
- `output`：可选。给定路径时把 Markdown 写入文件并返回文本。
- `use_vlm_fallback`：可选，默认 `true`。为 `false` 时只走本地 OCR。

## 降级行为

- 本地 OCR 未安装或识别失败、且未配置可用模型时，返回可读提示，不抛异常中断主流程。
- 本地 OCR 置信度低于阈值时，自动转多模态模型重判；模型不可用则回退本地已得到的文本。

## 示例

```python
handle_request("recognize", image="note.jpg")
handle_request("recognize", images=["note1.jpg", "note2.png"], output="notes.md")
handle_request("recognize", image="note.jpg", use_vlm_fallback=False)
```
