"""Butler Note Scan Skill — 图片/手写笔记识别为 Markdown。

分层约定：
- 本地识别复用 ``package.document.translate_system.ocr.OcrEngine``；
- 本地不可用或置信度不足时，复用 ``butler.core.llm_providers`` 做多模态兜底；
- 本技能只做编排与格式整理，不重复实现 OCR 或模型调用。
"""

from __future__ import annotations

import base64
import io
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger("butler.skill.note_scan")

# 本地 OCR 置信度低于该值时，视为需要模型兜底重判。
CONFIDENCE_THRESHOLD = 0.5

_MIME_BY_EXT = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
}

_VLM_PROMPT = (
    "请逐行转录这张手写/笔记图片中的内容，保持原文顺序，按纸面分区分节：\n"
    "1. 潦草处结合上下文推断，不确定的词用〔?〕标注；\n"
    "2. 不要补写原图没有的内容；\n"
    "3. 直接输出 Markdown 纯文本，不要解释你做了什么。"
)


def _mime(path: str) -> str:
    return _MIME_BY_EXT.get(Path(path).suffix.lower(), "image/png")


def _normalize_conf(conf: float) -> float:
    """把 OCR 置信度统一到 0–1：pytesseract 是 0–100，paddle 是 0–1。"""
    if conf > 1.0:
        return min(conf / 100.0, 1.0)
    return max(conf, 0.0)


def _encode_image(image_bytes: bytes) -> bytes:
    """读图并限制宽度，转 PNG 字节，控制 base64 体积。"""
    from PIL import Image

    img = Image.open(io.BytesIO(image_bytes))
    w, h = img.size
    if w > 1200:
        img = img.resize((1200, int(h * 1200 / w)))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _local_ocr(image_bytes: bytes) -> tuple[str, float]:
    """走本地 OCR 引擎，返回 (文本, 归一化后 0–1 的置信度)；不可用则抛异常。"""
    from package.document.translate_system.ocr import OcrEngine

    result = OcrEngine().recognize(image_bytes)
    return result.text.strip(), _normalize_conf(float(result.confidence or 0.0))


def _vlm_transcribe(image_bytes: bytes, mime: str) -> str:
    """走 OpenAI 兼容多模态模型转录；模型不可用则抛异常。"""
    from butler.core.llm_providers import chat_completions, resolve_llm_config

    cfg = resolve_llm_config()
    if not cfg.is_usable:
        raise RuntimeError("未配置可用的 AI 模型（检查 AI_PROVIDER 与对应 *_API_KEY）")

    b64 = base64.b64encode(_encode_image(image_bytes)).decode()
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": _VLM_PROMPT},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime};base64,{b64}"},
                },
            ],
        }
    ]
    content, *_ = chat_completions(cfg, messages, temperature=0.1, max_tokens=8000)
    return (content or "").strip()


def _recognize_one(path: str, use_vlm_fallback: bool) -> tuple[str, str]:
    """识别单张图片，返回 (Markdown 正文, 来源说明)。"""
    data = Path(path).read_bytes()

    local_text = ""
    local_conf = 0.0
    local_ok = False
    try:
        local_text, local_conf = _local_ocr(data)
        local_ok = bool(local_text)
    except Exception as exc:  # noqa: BLE001 - 本地 OCR 是可选依赖，缺失不阻断
        logger.debug("本地 OCR 不可用: %s", exc)

    if local_ok and local_conf >= CONFIDENCE_THRESHOLD:
        return local_text, f"本地 OCR（置信度 {local_conf:.2f}）"

    if use_vlm_fallback:
        try:
            vlm_text = _vlm_transcribe(data, _mime(path))
            if vlm_text:
                return vlm_text, "多模态模型兜底"
        except Exception as exc:  # noqa: BLE001 - 兜底失败则回退本地结果
            logger.debug("VLM 兜底失败: %s", exc)
            if local_text:
                return local_text, f"本地 OCR（置信度 {local_conf:.2f}，模型兜底失败：{exc}）"
            return "", f"识别失败：本地 OCR 与模型兜底均不可用（{exc}）"

    if local_text:
        return local_text, f"本地 OCR（置信度 {local_conf:.2f}）"

    return "", "识别失败：本地 OCR 未得到文本，且未启用/不可用模型兜底"


def recognize(paths: list[str], use_vlm_fallback: bool = True) -> str:
    """逐张识别图片并合并为 Markdown。"""
    sections: list[str] = []
    notes: list[str] = []

    for idx, raw in enumerate(paths, start=1):
        # 兼容调用方传入的是路径字符串或列表
        path = str(raw)
        text, note = _recognize_one(path, use_vlm_fallback)
        notes.append(f"- `{Path(path).name}`：{note}")
        if text:
            heading = f"### 图片 {idx} · {Path(path).name}"
            sections.append(f"{heading}\n\n{text}")
        else:
            sections.append(f"### 图片 {idx} · {Path(path).name}\n\n（未识别到文字）")

    header = "# 笔记转录\n"
    meta = "> 识别来源：\n" + "\n".join(notes)
    return header + "\n" + meta + "\n\n" + "\n\n".join(sections)


def handle_request(action: str, **kwargs: Any) -> Any:
    """Butler 技能入口。"""
    if action in ("help", ""):
        return (
            "### 📝 Note Scan 笔记识别\n\n"
            "**识别图片** (action: `recognize` / `transcribe`):\n"
            "- `image`：单张图片路径；或 `images`：多张图片路径列表\n"
            "- `output`：可选，Markdown 落盘路径\n"
            "- `use_vlm_fallback`：可选，默认 true，false 时仅本地 OCR\n\n"
            "示例：\n"
            '- `handle_request("recognize", image="note.jpg")`\n'
            '- `handle_request("recognize", images=["a.jpg", "b.png"], output="notes.md")`'
        )

    if action not in ("recognize", "run", "transcribe", "scan"):
        return f"未知动作: {action}（可用动作：recognize / help）"

    image = kwargs.get("image") or kwargs.get("path")
    images = kwargs.get("images")
    if isinstance(images, str):
        images = [images]
    if not images and image:
        images = [image]
    if not images:
        return "错误：请提供 image 或 images（图片路径）。"

    use_vlm = kwargs.get("use_vlm_fallback", kwargs.get("vlm", True))
    if isinstance(use_vlm, str):
        use_vlm = use_vlm.lower() not in ("0", "false", "no", "off")

    markdown = recognize([str(p) for p in images], use_vlm_fallback=bool(use_vlm))

    output = kwargs.get("output") or kwargs.get("out")
    if output:
        out_path = Path(output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(markdown, encoding="utf-8")
        return f"已保存：{out_path}\n\n" + markdown

    return markdown
