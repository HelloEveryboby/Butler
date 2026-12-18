"""翻译系统 BHL WebSocket 服务端。

供 Chrome 扩展的 butler-bhl Provider 调用，统一走后端翻译系统。
协议与 frontend/translate/background/providers/butler-bhl.ts 对齐。

请求:
  {"action": "translate.text", "payload": {"id": "...", "text": "...", "from": "auto", "to": "zh-CN"}}
响应:
  {"action": "translate.result", "payload": {"id": "...", "translated": "..."}}

批量（扩展按段落批量翻译，走缓存 / 术语表 / 批量编号解析）:
  {"action": "translate.batch", "payload": {"id": "...", "texts": ["...", "..."], "to": "zh-CN"}}
响应:
  {"action": "translate.batch.result", "payload": {"id": "...", "translations": ["...", "..."]}}

文档上下文（一次 LLM 调用抽出摘要与术语，术语写入术语表）:
  {"action": "translate.begin", "payload": {"id": "...", "text": "<标题 + 开头正文>", "to": "zh-CN"}}
响应:
  {"action": "translate.begin.result", "payload": {"id": "...", "terms": [{"source": "...", "target": "..."}]}}

额外支持（用于扩展与后端术语表/历史同步）:
  glossary.list  -> glossary.data
  glossary.add   -> ok
  history.list   -> history.data
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import tempfile
from pathlib import Path

try:
    import websockets
except ImportError:  # pragma: no cover
    websockets = None

from .engine import TranslationSystem

logger = logging.getLogger("butler.translate.bhl")


class TranslationBHPServer:
    """翻译系统的 WebSocket 服务端。"""

    def __init__(
        self, system: TranslationSystem | None = None, host: str = "127.0.0.1", port: int = 8765
    ):
        if websockets is None:
            raise RuntimeError("websockets library is required for the BHL server")
        self.system = system or TranslationSystem()
        self.host = host
        self.port = port

    async def _handler(self, websocket):
        async for raw in websocket:
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            action = msg.get("action")
            payload = msg.get("payload", {}) or {}

            if action == "translate.text":
                await self._handle_translate(websocket, payload)
            elif action == "translate.batch":
                await self._handle_translate_batch(websocket, payload)
            elif action == "translate.begin":
                await self._handle_translate_begin(websocket, payload)
            elif action == "translate.image":
                await self._handle_translate_image(websocket, payload)
            elif action == "export.pdf":
                await self._handle_export_pdf(websocket, payload)
            elif action == "glossary.list":
                await websocket.send(
                    json.dumps(
                        {
                            "action": "glossary.data",
                            "payload": {"terms": self.system.glossary.all()},
                        },
                        ensure_ascii=False,
                    )
                )
            elif action == "glossary.add":
                self.system.glossary.add(payload.get("source", ""), payload.get("target", ""))
                await websocket.send(json.dumps({"action": "ok"}))
            elif action == "history.list":
                entries = [
                    e.to_dict() for e in self.system.history.all(limit=payload.get("limit", 50))
                ]
                await websocket.send(
                    json.dumps(
                        {
                            "action": "history.data",
                            "payload": {"entries": entries},
                        },
                        ensure_ascii=False,
                    )
                )
            else:
                await websocket.send(
                    json.dumps(
                        {"action": "error", "payload": {"message": f"unknown action: {action}"}}
                    )
                )

    async def _handle_translate(self, websocket, payload):
        req_id = payload.get("id")
        text = payload.get("text", "")
        from_lang = payload.get("from", "auto")
        to_lang = payload.get("to", "zh-CN")
        try:
            translated = await asyncio.to_thread(
                        self.system.translate, text, to=to_lang, from_lang=from_lang
                    )
            await websocket.send(
                json.dumps(
                    {
                        "action": "translate.result",
                        "payload": {"id": req_id, "translated": translated},
                    },
                    ensure_ascii=False,
                )
            )
        except Exception as e:  # noqa: BLE001
            logger.exception("translate.text failed")
            await websocket.send(
                json.dumps(
                    {
                        "action": "translate.error",
                        "payload": {"id": req_id, "error": str(e)},
                    },
                    ensure_ascii=False,
                )
            )

    async def _handle_translate_batch(self, websocket, payload):
        """批量翻译：扩展一次送多个段落，顺序原样返回。

        请求:  {"action":"translate.batch", "payload":{"id","texts":[...],"from","to"}}
        响应:  {"action":"translate.batch.result", "payload":{"id","translations":[...]}}
        """
        req_id = payload.get("id")
        texts = payload.get("texts") or []
        from_lang = payload.get("from", "auto")
        to_lang = payload.get("to", "zh-CN")
        if not isinstance(texts, list):
            await websocket.send(
                json.dumps(
                    {
                        "action": "translate.error",
                        "payload": {"id": req_id, "error": "texts 必须是字符串数组"},
                    },
                    ensure_ascii=False,
                )
            )
            return
        texts = [str(item) for item in texts]
        # 空串原样返回：不浪费一次模型调用，也保持顺序对齐
        blanks = [not text.strip() for text in texts]
        todo = [text for text, blank in zip(texts, blanks, strict=True) if not blank]
        try:
            if todo:
                batch_fn = getattr(self.system, "translate_batch", None)
                if callable(batch_fn):
                    done = list(await asyncio.to_thread(batch_fn, todo, to_lang, from_lang))
                else:  # 兼容只实现 translate() 的引擎（测试替身）
                    done = [
                        await asyncio.to_thread(
                            self.system.translate, text, to=to_lang, from_lang=from_lang
                        )
                        for text in todo
                    ]
            else:
                done = []
            queue = list(done)
            translations = [text if blank else queue.pop(0) for text, blank in zip(texts, blanks, strict=True)]
            await websocket.send(
                json.dumps(
                    {
                        "action": "translate.batch.result",
                        "payload": {"id": req_id, "translations": list(translations)},
                    },
                    ensure_ascii=False,
                )
            )
        except Exception as e:  # noqa: BLE001
            logger.exception("translate.batch failed")
            await websocket.send(
                json.dumps(
                    {"action": "translate.error", "payload": {"id": req_id, "error": str(e)}},
                    ensure_ascii=False,
                )
            )

    async def _handle_translate_begin(self, websocket, payload):
        """为整页建立文档上下文（摘要 + 术语），术语写入术语表供后续批次复用。"""
        req_id = payload.get("id")
        text = str(payload.get("text") or "")[:6000]
        to_lang = payload.get("to", "zh-CN")
        try:
            begin = getattr(self.system, "begin_document", None)
            ctx = await asyncio.to_thread(begin, text, to_lang) if callable(begin) else {}
            await websocket.send(
                json.dumps(
                    {
                        "action": "translate.begin.result",
                        "payload": {"id": req_id, "terms": (ctx or {}).get("terms", [])},
                    },
                    ensure_ascii=False,
                )
            )
        except Exception as e:  # noqa: BLE001
            # 上下文建不起来不阻断翻译，如实回报即可
            logger.warning("translate.begin failed: %s", e)
            await websocket.send(
                json.dumps(
                    {
                        "action": "translate.begin.result",
                        "payload": {"id": req_id, "terms": [], "error": str(e)},
                    },
                    ensure_ascii=False,
                )
            )

    async def _handle_translate_image(self, websocket, payload):
        """图片翻译：本地 OCR + 翻译，供扩展的截图翻译调用。

        请求:  {"action":"translate.image", "payload":{"id","base64","from","to"}}
        响应:  {"action":"translate.image.result", "payload":{"id","text","translated"}}
        """
        req_id = payload.get("id")
        from_lang = payload.get("from", "auto")
        to_lang = payload.get("to", "zh-CN")
        try:
            from .ocr import ocr_engine

            result = await asyncio.to_thread(ocr_engine.recognize_base64, payload.get("base64", ""))
            text = (result.text or "").strip()
            if not text:
                raise RuntimeError("OCR 未识别到文字")

            translated = await asyncio.to_thread(
                        self.system.translate, text, to=to_lang, from_lang=from_lang
                    )
            await websocket.send(
                json.dumps(
                    {
                        "action": "translate.image.result",
                        "payload": {"id": req_id, "text": text, "translated": translated},
                    },
                    ensure_ascii=False,
                )
            )
        except Exception as e:  # noqa: BLE001
            logger.exception("translate.image failed")
            await websocket.send(
                json.dumps(
                    {
                        "action": "translate.error",
                        "payload": {"id": req_id, "error": str(e)},
                    },
                    ensure_ascii=False,
                )
            )

    async def _handle_export_pdf(self, websocket, payload):
        """双语 PDF 导出：base64 → 临时文件 → doc_export → data URL。

        请求:  {"action":"export.pdf", "payload":{"id","pdfBase64","filename","to"}}
        响应:  {"action":"export.pdf.result", "payload":{"id","dataUrl","filename"}}
        失败:  {"action":"export.pdf.error", "payload":{"id","message"}}
        """
        req_id = payload.get("id")
        to_lang = payload.get("to", "zh-CN")
        filename = str(payload.get("filename") or "document.pdf")
        raw_b64 = payload.get("pdfBase64") or payload.get("base64") or ""
        if isinstance(raw_b64, str) and raw_b64.startswith("data:") and "," in raw_b64:
            raw_b64 = raw_b64.split(",", 1)[1]
        try:
            data = base64.b64decode(raw_b64)
            if not data:
                raise RuntimeError("未收到 PDF 文件内容")

            def _export() -> bytes:
                from .doc_export import export_bilingual

                with tempfile.TemporaryDirectory() as td:
                    in_path = Path(td) / "input.pdf"
                    in_path.write_bytes(data)
                    out_path = Path(td) / "output.bilingual.pdf"
                    result_path = export_bilingual(
                        str(in_path), str(out_path), to_lang, engine=self.system
                    )
                    return Path(result_path).read_bytes()

            out_bytes = await asyncio.to_thread(_export)
            b64 = base64.b64encode(out_bytes).decode("ascii")
            out_name = f"{Path(filename).stem or 'document'}.bilingual.pdf"
            await websocket.send(
                json.dumps(
                    {
                        "action": "export.pdf.result",
                        "payload": {
                            "id": req_id,
                            "dataUrl": f"data:application/pdf;base64,{b64}",
                            "filename": out_name,
                        },
                    },
                    ensure_ascii=False,
                )
            )
        except Exception as e:  # noqa: BLE001
            logger.exception("export.pdf failed")
            await websocket.send(
                json.dumps(
                    {
                        "action": "export.pdf.error",
                        "payload": {"id": req_id, "message": str(e)},
                    },
                    ensure_ascii=False,
                )
            )

    async def serve_forever(self):
        async with websockets.serve(self._handler, self.host, self.port):
            logger.info("Translation BHL server listening on ws://%s:%s", self.host, self.port)
            await asyncio.Future()  # run forever

    def run(self):
        asyncio.run(self.serve_forever())


def main():
    logging.basicConfig(level=logging.INFO)
    server = TranslationBHPServer()
    server.run()


if __name__ == "__main__":
    main()
