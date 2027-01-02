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
  glossary.list   -> glossary.data
  glossary.add    -> ok
  glossary.remove -> glossary.data（含 removed）
  history.list    -> history.data

多场景能力（扩展的 PDF / 文档 / 图片 / 服务切换）:
  export.pdf      -> export.pdf.result（dataUrl）
  export.document -> export.document.result（PDF/EPUB/HTML/TXT/MD/SRT/VTT 双语导出）
  translate.image -> translate.image.result（OCR + 翻译）
  providers.list / providers.select -> providers.data
  preset.list / preset.select       -> preset.data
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

_MIME_BY_EXT = {
    ".pdf": "application/pdf",
    ".epub": "application/epub+zip",
    ".html": "text/html",
    ".htm": "text/html",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".srt": "application/x-subrip",
    ".vtt": "text/vtt",
    ".txt": "text/plain",
}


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
            elif action == "export.document":
                await self._handle_export_document(websocket, payload)
            elif action == "glossary.remove":
                await self._handle_glossary_remove(websocket, payload)
            elif action == "providers.list":
                await self._send_providers(websocket, payload)
            elif action == "providers.select":
                await self._handle_provider_select(websocket, payload)
            elif action == "preset.list":
                await self._send_presets(websocket, payload)
            elif action == "preset.select":
                await self._handle_preset_select(websocket, payload)
            elif action == "glossary.list":
                await websocket.send(
                    json.dumps(
                        {
                            "action": "glossary.data",
                            "payload": {
                                "id": payload.get("id"),
                                "terms": self.system.glossary.all(),
                            },
                        },
                        ensure_ascii=False,
                    )
                )
            elif action == "glossary.add":
                self.system.glossary.add(payload.get("source", ""), payload.get("target", ""))
                await websocket.send(
                    json.dumps(
                        {
                            "action": "ok",
                            "payload": {
                                "id": payload.get("id"),
                                "ok": True,
                                "terms": self.system.glossary.all(),
                            },
                        },
                        ensure_ascii=False,
                    )
                )
            elif action == "history.list":
                entries = [
                    e.to_dict() for e in self.system.history.all(limit=payload.get("limit", 50))
                ]
                await websocket.send(
                    json.dumps(
                        {
                            "action": "history.data",
                            "payload": {"id": payload.get("id"), "entries": entries},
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
            translations = [
                text if blank else queue.pop(0) for text, blank in zip(texts, blanks, strict=True)
            ]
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
        """图片翻译：本地 OCR + 逐行/整段翻译，供扩展的图片翻译、漫画气泡重绘与扫描件 PDF 使用。

        请求:  {"action":"translate.image", "payload":{"id","base64","from","to"}}
        响应:  {"action":"translate.image.result",
                "payload":{"id","text","translated","regions":[...],"width","height"}}

        regions: [{"source","translated","bbox":{"x0","y0","x1","y1"},"confidence"}]
        bbox 坐标是 OCR 输入图片的像素坐标；扩展按显示尺寸缩放后原位覆盖/回填。
        """
        req_id = payload.get("id")
        from_lang = payload.get("from", "auto") or "auto"
        to_lang = payload.get("to", "zh-CN") or "zh-CN"
        raw_b64 = (
            payload.get("base64")
            or payload.get("imageBase64")
            or payload.get("fileBase64")
            or ""
        )
        if isinstance(raw_b64, str) and raw_b64.strip().startswith("data:") and "," in raw_b64:
            raw_b64 = raw_b64.split(",", 1)[1]
        try:
            if not raw_b64:
                raise RuntimeError("未收到图片内容")
            from .ocr import ocr_engine

            result = await asyncio.to_thread(ocr_engine.recognize_base64, raw_b64)
            text = str(getattr(result, "text", "") or "").strip()
            width = int(getattr(result, "width", 0) or 0)
            height = int(getattr(result, "height", 0) or 0)

            regions: list[dict] = []
            for word in list(getattr(result, "words", None) or []):
                if isinstance(word, dict):
                    w_text = word.get("text", "")
                    bbox = word.get("bbox") or {}
                    conf = word.get("confidence", 0.0)
                else:
                    w_text = getattr(word, "text", "")
                    bbox = getattr(word, "bbox", None) or {}
                    conf = getattr(word, "confidence", 0.0)
                w_text = str(w_text or "").strip()
                if not w_text or not isinstance(bbox, dict):
                    continue
                try:
                    x0 = float(bbox.get("x0", 0.0))
                    y0 = float(bbox.get("y0", 0.0))
                    x1 = float(bbox.get("x1", 0.0))
                    y1 = float(bbox.get("y1", 0.0))
                    confidence = float(conf or 0.0)
                except (TypeError, ValueError):
                    continue
                if x1 <= x0 or y1 <= y0:
                    continue
                regions.append(
                    {
                        "source": w_text,
                        "translated": "",
                        "bbox": {"x0": x0, "y0": y0, "x1": x1, "y1": y1},
                        "confidence": confidence,
                    }
                )

            if not text and regions:
                text = "\n".join(region["source"] for region in regions)
            if not text and not regions:
                raise RuntimeError("OCR 未识别到文字")

            translated = ""
            if regions:
                translations = await asyncio.to_thread(
                    self.system.translate_batch,
                    [region["source"] for region in regions],
                    to=to_lang,
                    from_lang=from_lang,
                )
                translated_parts: list[str] = []
                for region, value in zip(regions, translations or []):
                    item = str(value or "").strip()
                    region["translated"] = item
                    if item:
                        translated_parts.append(item)
                translated = "\n".join(translated_parts)
            if not translated and text:
                translated = await asyncio.to_thread(
                    self.system.translate, text, to=to_lang, from_lang=from_lang
                )

            await websocket.send(
                json.dumps(
                    {
                        "action": "translate.image.result",
                        "payload": {
                            "id": req_id,
                            "text": text,
                            "translated": translated,
                            "regions": regions,
                            "width": width,
                            "height": height,
                        },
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

    async def _handle_export_document(self, websocket, payload):
        """通用双语文档导出：PDF / EPUB / HTML / TXT / Markdown / SRT / VTT。

        请求:  {"action":"export.document",
                "payload":{"id","fileBase64"|"base64","filename","to","from"}}
        响应:  {"action":"export.document.result",
                "payload":{"id","dataUrl","filename","format","size"}}
        失败:  {"action":"export.document.error","payload":{"id","error","message"}}
        """
        req_id = payload.get("id")
        to_lang = payload.get("to", "zh-CN") or "zh-CN"
        from_lang = payload.get("from", "auto") or "auto"
        filename = str(payload.get("filename") or "document.txt")
        raw_b64 = payload.get("fileBase64") or payload.get("base64") or ""
        if isinstance(raw_b64, str) and raw_b64.startswith("data:") and "," in raw_b64:
            raw_b64 = raw_b64.split(",", 1)[1]
        ext = Path(filename).suffix.lower() or ".txt"
        try:
            data = base64.b64decode(raw_b64)
            if not data:
                raise RuntimeError("未收到文件内容")

            def _export() -> bytes:
                from .doc_export import export_bilingual

                with tempfile.TemporaryDirectory() as td:
                    in_path = Path(td) / f"input{ext}"
                    out_path = Path(td) / f"output.bilingual{ext}"
                    in_path.write_bytes(data)
                    result_path = export_bilingual(
                        str(in_path),
                        str(out_path),
                        to_lang,
                        source_lang=from_lang,
                        engine=self.system,
                    )
                    return Path(result_path).read_bytes()

            out_bytes = await asyncio.to_thread(_export)
            b64 = base64.b64encode(out_bytes).decode("ascii")
            mime = _MIME_BY_EXT.get(ext, "application/octet-stream")
            stem = Path(filename).stem or "document"
            out_name = f"{stem}.bilingual{ext}"
            await websocket.send(
                json.dumps(
                    {
                        "action": "export.document.result",
                        "payload": {
                            "id": req_id,
                            "dataUrl": f"data:{mime};base64,{b64}",
                            "filename": out_name,
                            "format": ext.lstrip("."),
                            "size": len(out_bytes),
                        },
                    },
                    ensure_ascii=False,
                )
            )
        except Exception as e:  # noqa: BLE001
            logger.exception("export.document failed")
            await websocket.send(
                json.dumps(
                    {
                        "action": "export.document.error",
                        "payload": {"id": req_id, "error": str(e), "message": str(e)},
                    },
                    ensure_ascii=False,
                )
            )

    async def _handle_glossary_remove(self, websocket, payload):
        """删除一条术语：返回最新术语表与是否删掉。"""
        source = str(payload.get("source") or "").strip()
        removed = bool(self.system.remove_term(source)) if source else False
        await websocket.send(
            json.dumps(
                {
                    "action": "glossary.data",
                    "payload": {
                        "id": payload.get("id"),
                        "terms": self.system.glossary.all(),
                        "removed": removed,
                    },
                },
                ensure_ascii=False,
            )
        )

    async def _send_providers(self, websocket, payload):
        providers = [
            {
                "id": p.id,
                "name": p.name,
                "type": p.type,
                "model": p.model,
                "enabled": p.enabled,
                "active": p.id == self.system.config.active_provider_id,
            }
            for p in self.system.config.providers
        ]
        await websocket.send(
            json.dumps(
                {
                    "action": "providers.data",
                    "payload": {
                        "id": payload.get("id"),
                        "providers": providers,
                        "active": self.system.config.active_provider_id,
                        "chain": list(self.system.config.fallback_chain),
                    },
                },
                ensure_ascii=False,
            )
        )

    async def _handle_provider_select(self, websocket, payload):
        """切换主翻译源（移到降级链首位）。不存在/不可用时如实报错。"""
        provider_id = str(payload.get("id") or "")
        if not provider_id or self.system.config.get_provider(provider_id) is None:
            await websocket.send(
                json.dumps(
                    {
                        "action": "providers.error",
                        "payload": {"id": payload.get("id"), "error": f"unknown provider: {provider_id}"},
                    },
                    ensure_ascii=False,
                )
            )
            return
        try:
            await asyncio.to_thread(self.system.set_active_provider, provider_id)
        except Exception as e:  # noqa: BLE001
            await websocket.send(
                json.dumps(
                    {
                        "action": "providers.error",
                        "payload": {"id": payload.get("id"), "error": str(e)},
                    },
                    ensure_ascii=False,
                )
            )
            return
        await self._send_providers(websocket, {"id": payload.get("id")})

    async def _send_presets(self, websocket, payload):
        presets = [
            {"id": p.id, "name": p.name, "identity": p.identity, "builtin": p.builtin}
            for p in self.system.list_presets().values()
        ]
        await websocket.send(
            json.dumps(
                {
                    "action": "preset.data",
                    "payload": {"id": payload.get("id"), "presets": presets, "active": self.system.preset_id},
                },
                ensure_ascii=False,
            )
        )

    async def _handle_preset_select(self, websocket, payload):
        preset_id = str(payload.get("id") or "")
        presets = self.system.list_presets()
        if not preset_id or preset_id not in presets:
            await websocket.send(
                json.dumps(
                    {
                        "action": "preset.error",
                        "payload": {"id": payload.get("id"), "error": f"unknown preset: {preset_id}"},
                    },
                    ensure_ascii=False,
                )
            )
            return
        self.system.set_preset(preset_id)
        await self._send_presets(websocket, {"id": payload.get("id")})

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
