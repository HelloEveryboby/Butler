"""本地 OCR 能力（可选组件）。

优先级：
  1. PaddleOCR（中文识别效果最好）
  2. pytesseract + 系统 tesseract 二进制
  3. 都没有 → 抛出 OCRUnavailable，由上层给用户明确提示

设计为【可选依赖】：不安装任何 OCR 也能用文本/PDF 翻译，
只有 translate.image / 截图翻译 / 漫画重绘 / 扫描件 PDF 需要它。

识别结果除了整段文本，还会给出按「行」聚合的 words（bbox + 置信度）与图片尺寸，
供扩展做漫画气泡原位重绘、扫描件 PDF 按坐标回填。
"""

from __future__ import annotations

import base64
import io
import logging
from dataclasses import dataclass, field

logger = logging.getLogger("butler.translate.ocr")


class OCRUnavailable(RuntimeError):
    """没有可用的 OCR 引擎。"""


@dataclass
class OCRWord:
    text: str
    bbox: dict = field(default_factory=dict)
    confidence: float = 0.0


@dataclass
class OCRResult:
    text: str
    confidence: float = 0.0
    words: list[OCRWord] = field(default_factory=list)
    width: int = 0
    height: int = 0


def _bbox_from_points(xs: list[float], ys: list[float]) -> dict:
    return {
        "x0": float(min(xs)),
        "y0": float(min(ys)),
        "x1": float(max(xs)),
        "y1": float(max(ys)),
    }


def _group_tesseract_lines(data: dict) -> list[OCRWord]:
    """把 tesseract 的逐词结果按 (block, par, line) 聚成行。

    逐词翻译会把一句话拆碎；漫画气泡/扫描件 PDF 需要按行（或段落）给出
    一个完整译文与一个合并后的 bbox。
    """
    groups: dict[tuple, list[tuple[int, str, float, dict]]] = {}
    count = len(data.get("text", []))
    for i in range(count):
        text = (data.get("text", [])[i] or "").strip()
        if not text:
            continue
        try:
            conf = float(data["conf"][i])
        except (KeyError, TypeError, ValueError):
            conf = -1.0
        left = int(data["left"][i])
        top = int(data["top"][i])
        width = int(data["width"][i])
        height = int(data["height"][i])
        key = (
            data.get("block_num", [0] * count)[i],
            data.get("par_num", [0] * count)[i],
            data.get("line_num", [0] * count)[i],
        )
        groups.setdefault(key, []).append(
            (left, text, conf, {"left": left, "top": top, "width": width, "height": height})
        )

    lines: list[OCRWord] = []
    for key in sorted(groups.keys()):
        items = sorted(groups[key], key=lambda item: item[0])
        texts = [item[1] for item in items]
        # 中文行内 tesseract 也会插空格，按相邻 token 是否 CJK 决定连接符
        joined = ""
        for token in texts:
            if not joined:
                joined = token
                continue
            if joined[-1].isascii() or token[0].isascii():
                joined += " " + token
            else:
                joined += token
        confs = [max(0.0, item[2]) for item in items]
        boxes = [item[3] for item in items]
        x0 = min(box["left"] for box in boxes)
        y0 = min(box["top"] for box in boxes)
        x1 = max(box["left"] + box["width"] for box in boxes)
        y1 = max(box["top"] + box["height"] for box in boxes)
        lines.append(
            OCRWord(
                text=joined.strip(),
                bbox={"x0": float(x0), "y0": float(y0), "x1": float(x1), "y1": float(y1)},
                confidence=(sum(confs) / len(confs)) if confs else 0.0,
            )
        )
    return lines


class OcrEngine:
    """惰性初始化的 OCR 引擎。"""

    def __init__(self) -> None:
        self._engine = None
        self._kind: str | None = None

    @property
    def available(self) -> bool:
        try:
            self._ensure()
            return True
        except OCRUnavailable:
            return False

    @property
    def kind(self) -> str | None:
        self._ensure()
        return self._kind

    def _ensure(self) -> None:
        if self._engine is not None:
            return

        # 1) PaddleOCR
        try:
            from paddleocr import PaddleOCR  # type: ignore

            self._engine = PaddleOCR(use_angle_cls=True, lang="ch", show_log=False)
            self._kind = "paddleocr"
            logger.info("OCR engine: PaddleOCR")
            return
        except Exception as exc:  # noqa: BLE001
            logger.debug("PaddleOCR 不可用: %s", exc)

        # 2) pytesseract
        try:
            import pytesseract  # type: ignore  # noqa: F401

            self._engine = "pytesseract"
            self._kind = "pytesseract"
            logger.info("OCR engine: pytesseract")
            return
        except Exception as exc:  # noqa: BLE001
            logger.debug("pytesseract 不可用: %s", exc)

        raise OCRUnavailable(
            "未安装 OCR 引擎。请安装其一后重试：\n"
            "  pip install paddleocr paddlepaddle     # 推荐，中文识别最佳\n"
            "  pip install pytesseract                # 需要系统安装 tesseract\n"
            "也可以在浏览器扩展端使用本地 tesseract.js（无需后端）。"
        )

    # ---------- 对外接口 ----------

    def recognize(self, image_bytes: bytes) -> OCRResult:
        """识别图片字节中的文字。"""
        self._ensure()

        if self._kind == "paddleocr":
            return self._run_paddle(image_bytes)
        return self._run_pytesseract(image_bytes)

    def recognize_base64(self, data: str) -> OCRResult:
        """识别 base64（可带 data: 前缀）中的文字。"""
        if "," in data and data.strip().startswith("data:"):
            data = data.split(",", 1)[1]
        return self.recognize(base64.b64decode(data))

    # ---------- 实现 ----------

    def _run_paddle(self, image_bytes: bytes) -> OCRResult:
        import numpy as np  # type: ignore
        from PIL import Image  # type: ignore

        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        width, height = img.size
        result = self._engine.ocr(np.array(img), cls=True)

        words: list[OCRWord] = []
        lines: list[str] = []
        confs: list[float] = []

        for page in result or []:
            for item in page or []:
                # item = [box, (text, conf)]
                try:
                    box, (text, conf) = item[0], item[1]
                except (IndexError, TypeError, ValueError):
                    continue
                text = (text or "").strip()
                if not text:
                    continue
                lines.append(text)
                confs.append(float(conf or 0.0))
                xs = [p[0] for p in box]
                ys = [p[1] for p in box]
                words.append(
                    OCRWord(
                        text=text,
                        bbox=_bbox_from_points(xs, ys),
                        confidence=float(conf or 0.0),
                    )
                )

        return OCRResult(
            text="\n".join(lines),
            confidence=(sum(confs) / len(confs)) if confs else 0.0,
            words=words,
            width=width,
            height=height,
        )

    def _run_pytesseract(self, image_bytes: bytes) -> OCRResult:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore

        img = Image.open(io.BytesIO(image_bytes))
        width, height = img.size
        try:
            data = pytesseract.image_to_data(
                img, lang="chi_sim+eng", output_type=pytesseract.Output.DICT
            )
        except Exception as exc:  # noqa: BLE001
            # 系统没装中文语言包时退回英文，至少别整条链路失败
            logger.debug("pytesseract chi_sim+eng 失败，退回 eng：%s", exc)
            data = pytesseract.image_to_data(
                img, lang="eng", output_type=pytesseract.Output.DICT
            )

        words = _group_tesseract_lines(data)
        confs = [word.confidence for word in words]
        return OCRResult(
            text="\n".join(word.text for word in words),
            confidence=(sum(confs) / len(confs)) if confs else 0.0,
            words=words,
            width=width,
            height=height,
        )


# 模块级单例
ocr_engine = OcrEngine()
