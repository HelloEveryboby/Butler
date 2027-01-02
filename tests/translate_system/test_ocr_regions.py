"""OCR 行聚合与 translate.image regions 协议测试。

覆盖 v0.4 新能力依赖的后端协议面：
- pytesseract 逐词结果按行聚合并返回图片尺寸（漫画重绘/扫描件 PDF 需要 bbox）；
- translate.image 返回 regions（source/translated/bbox/confidence）以及 width/height，
  同时保留整段 text/translated 兼容旧调用。
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import sys
from types import SimpleNamespace

from package.document.translate_system.ocr import OCRResult, OCRWord, OcrEngine


class _FakeWS:
    def __init__(self):
        self.sent = []

    async def send(self, data):
        self.sent.append(json.loads(data))


class _RegionEngine:
    def __init__(self):
        self.batch_calls = []

    def translate(self, text, to=None, **kwargs):
        return f"译文:{text}"

    def translate_batch(self, texts, to=None, from_lang="auto"):
        self.batch_calls.append(list(texts))
        return [f"译文:{text}" for text in texts]


def test_tesseract_words_are_grouped_into_lines(monkeypatch):
    from PIL import Image

    image = Image.new("RGB", (320, 200), (255, 255, 255))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")

    data = {
        "text": ["", "Hello", "world", "", "Second", "line"],
        "conf": ["-1", "91", "88", "-1", "95", "90"],
        "left": [0, 20, 80, 0, 20, 110],
        "top": [0, 30, 30, 0, 90, 90],
        "width": [0, 55, 50, 0, 80, 40],
        "height": [0, 18, 18, 0, 18, 18],
        "block_num": [0, 1, 1, 0, 1, 1],
        "par_num": [0, 1, 1, 0, 1, 1],
        "line_num": [0, 1, 1, 0, 2, 2],
    }

    class _FakeTesseract:
        class Output:
            DICT = "dict"

        @staticmethod
        def image_to_data(img, lang=None, output_type=None):
            return data

    monkeypatch.setitem(sys.modules, "pytesseract", _FakeTesseract)
    engine = OcrEngine()
    engine._engine = "pytesseract"
    engine._kind = "pytesseract"
    result = engine.recognize(buffer.getvalue())

    assert result.width == 320 and result.height == 200
    assert len(result.words) == 2
    first, second = result.words
    assert first.text == "Hello world"
    assert first.bbox == {"x0": 20.0, "y0": 30.0, "x1": 130.0, "y1": 48.0}
    assert first.confidence > 80
    assert second.text == "Second line"
    assert second.bbox["y0"] == 90.0
    assert "Hello world" in result.text and "Second line" in result.text


def test_translate_image_returns_regions(tmp_path, monkeypatch):
    from package.document.translate_system import ocr as ocr_mod
    from package.document.translate_system.config import TranslateSystemConfig
    from package.document.translate_system.engine import TranslationSystem
    from package.document.translate_system.server import TranslationBHPServer

    class _FakeOcr:
        def recognize_base64(self, data):
            return OCRResult(
                text="Hello\nWorld",
                confidence=0.93,
                width=320,
                height=240,
                words=[
                    OCRWord(
                        text="Hello",
                        bbox={"x0": 20, "y0": 30, "x1": 120, "y1": 54},
                        confidence=0.96,
                    ),
                    OCRWord(
                        text="World",
                        bbox={"x0": 20, "y0": 80, "x1": 140, "y1": 108},
                        confidence=0.9,
                    ),
                ],
            )

    monkeypatch.setattr(ocr_mod, "ocr_engine", _FakeOcr())
    system = TranslationSystem(TranslateSystemConfig(data_dir=str(tmp_path)))
    engine = _RegionEngine()
    system._provider = SimpleNamespace(
        name="region-test",
        translate=lambda text, from_lang, to_lang: f"译文:{text}",
        translate_batch=lambda texts, from_lang, to_lang: [f"译文:{t}" for t in texts],
        chat=lambda system_prompt, user_prompt: "{}",
        set_prompt_extras=lambda extras: None,
        set_fewshot=lambda pairs: None,
    )
    server = TranslationBHPServer(system)
    ws = _FakeWS()
    payload = {
        "id": "img-1",
        "base64": "data:image/png;base64," + base64.b64encode(b"fake").decode(),
        "to": "zh-CN",
    }
    asyncio.run(server._handle_translate_image(ws, payload))
    assert ws.sent and ws.sent[0]["action"] == "translate.image.result"
    body = ws.sent[0]["payload"]
    assert body["id"] == "img-1"
    assert body["width"] == 320 and body["height"] == 240
    assert body["text"] == "Hello\nWorld"
    assert len(body["regions"]) == 2
    first, second = body["regions"]
    assert first["source"] == "Hello"
    assert first["translated"] == "译文:Hello"
    assert first["bbox"] == {"x0": 20.0, "y0": 30.0, "x1": 120.0, "y1": 54.0}
    assert second["bbox"]["x1"] == 140.0
    assert "译文:Hello" in body["translated"] and "译文:World" in body["translated"]
    _ = engine  # 保留变量说明：本测试用 provider 替身，不触网


def test_translate_image_falls_back_to_full_text_when_no_words(tmp_path, monkeypatch):
    from package.document.translate_system import ocr as ocr_mod
    from package.document.translate_system.config import TranslateSystemConfig
    from package.document.translate_system.engine import TranslationSystem
    from package.document.translate_system.server import TranslationBHPServer

    class _FakeOcr:
        def recognize_base64(self, data):
            return SimpleNamespace(text="Hello from image", confidence=0.99, words=[])

    monkeypatch.setattr(ocr_mod, "ocr_engine", _FakeOcr())
    system = TranslationSystem(TranslateSystemConfig(data_dir=str(tmp_path)))
    system._provider = SimpleNamespace(
        name="region-test",
        translate=lambda text, from_lang, to_lang: f"译文:{text}",
        translate_batch=lambda texts, from_lang, to_lang: [f"译文:{t}" for t in texts],
        chat=lambda system_prompt, user_prompt: "{}",
        set_prompt_extras=lambda extras: None,
        set_fewshot=lambda pairs: None,
    )
    server = TranslationBHPServer(system)
    ws = _FakeWS()
    asyncio.run(
        server._handle_translate_image(
            ws, {"id": "img-2", "base64": base64.b64encode(b"x").decode(), "to": "zh-CN"}
        )
    )
    body = ws.sent[0]["payload"]
    assert body["text"] == "Hello from image"
    assert body["translated"].startswith("译文:")
    assert body["regions"] == []
    assert body["width"] == 0 and body["height"] == 0
