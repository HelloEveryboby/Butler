"""BHL 服务端多场景 action 的回归测试。

覆盖扩展端升级新增的协议面：
- export.document：TXT/HTML 等通用双语文档导出（dataUrl 往返）；
- glossary.remove：删除术语并回传最新术语表；
- providers.list / providers.select：列出与切换主翻译源，未知 id 如实报错；
- preset.list / preset.select：列出与切换 AI 专家预设，未知 id 如实报错。
"""

from __future__ import annotations

import asyncio
import base64
import json

from package.document.translate_system.config import TranslateSystemConfig
from package.document.translate_system.engine import TranslationSystem
from package.document.translate_system.server import TranslationBHPServer

from .conftest import MockEngine


class _FakeWS:
    def __init__(self):
        self.sent = []

    async def send(self, data):
        self.sent.append(json.loads(data))


def _server(tmp_path) -> TranslationBHPServer:
    system = TranslationSystem(TranslateSystemConfig(data_dir=str(tmp_path)))
    # 只构造对象，不启动真实端口：直接调 handler
    return TranslationBHPServer(system)


def _call(server, handler_name, payload):
    ws = _FakeWS()
    asyncio.run(getattr(server, handler_name)(ws, payload))
    return ws.sent


def test_export_document_txt_roundtrip(tmp_path):
    server = _server(tmp_path)
    server.system = MockEngine()  # 不触碰真实网络翻译源
    raw = b"Hello world.\n\nSecond paragraph here.\n"
    payload = {
        "id": "req-1",
        "fileBase64": base64.b64encode(raw).decode("ascii"),
        "filename": "notes.txt",
        "to": "zh-CN",
    }
    sent = _call(server, "_handle_export_document", payload)
    assert sent and sent[0]["action"] == "export.document.result"
    body = sent[0]["payload"]
    assert body["filename"] == "notes.bilingual.txt"
    assert body["format"] == "txt"
    assert body["size"] > 0
    assert body["dataUrl"].startswith("data:text/plain;base64,")
    out = base64.b64decode(body["dataUrl"].split(",", 1)[1]).decode("utf-8")
    # 原文 + 译文都在，且按段交错
    assert "Hello world." in out and "译文:Hello world." in out


def test_export_document_html_inline_and_empty_payload(tmp_path):
    server = _server(tmp_path)
    server.system = MockEngine()
    html = "<html><body><p>Hello <a href='#'>link</a> world.</p></body></html>"
    sent = _call(
        server,
        "_handle_export_document",
        {
            "id": "req-2",
            "base64": "data:text/html;base64," + base64.b64encode(html.encode()).decode(),
            "filename": "page.html",
            "to": "zh-CN",
        },
    )
    assert sent[0]["action"] == "export.document.result"
    assert sent[0]["payload"]["format"] == "html"
    out = base64.b64decode(sent[0]["payload"]["dataUrl"].split(",", 1)[1]).decode("utf-8")
    assert "href=" in out and "译文:" in out

    empty = _call(server, "_handle_export_document", {"id": "req-3", "fileBase64": ""})
    assert empty[0]["action"] == "export.document.error"
    assert empty[0]["payload"]["id"] == "req-3"
    assert "未收到文件" in empty[0]["payload"]["error"]


def test_glossary_remove_reports_latest_terms(tmp_path):
    server = _server(tmp_path)
    server.system.glossary.add("Butler", "巴特勒")
    server.system.glossary.add("Harness", "约束内核")
    sent = _call(server, "_handle_glossary_remove", {"source": "Butler"})
    assert sent[0]["action"] == "glossary.data"
    assert sent[0]["payload"]["removed"] is True
    terms = sent[0]["payload"]["terms"]
    assert "Butler" not in terms and terms.get("Harness") == "约束内核"

    again = _call(server, "_handle_glossary_remove", {"source": "NoSuchTerm"})
    assert again[0]["payload"]["removed"] is False


def test_providers_list_and_select(tmp_path):
    server = _server(tmp_path)
    ws = _FakeWS()
    asyncio.run(server._send_providers(ws, {}))
    data = ws.sent[0]
    assert data["action"] == "providers.data"
    ids = [p["id"] for p in data["payload"]["providers"]]
    assert "google-free" in ids and "deepseek-default" in ids
    assert data["payload"]["active"] == "deepseek-default"

    ws2 = _FakeWS()
    asyncio.run(server._handle_provider_select(ws2, {"id": "google-free"}))
    assert ws2.sent[0]["action"] == "providers.data"
    assert ws2.sent[0]["payload"]["active"] == "google-free"
    assert server.system.config.active_provider_id == "google-free"

    ws3 = _FakeWS()
    asyncio.run(server._handle_provider_select(ws3, {"id": "nope"}))
    assert ws3.sent[0]["action"] == "providers.error"
    assert "unknown provider" in ws3.sent[0]["payload"]["error"]


def test_preset_list_and_select(tmp_path):
    server = _server(tmp_path)
    ws = _FakeWS()
    asyncio.run(server._send_presets(ws, {}))
    data = ws.sent[0]
    assert data["action"] == "preset.data"
    ids = [p["id"] for p in data["payload"]["presets"]]
    assert "general" in ids and len(ids) >= 7
    assert data["payload"]["active"] == "general"

    ws2 = _FakeWS()
    asyncio.run(server._handle_preset_select(ws2, {"id": "tech"}))
    assert ws2.sent[0]["action"] == "preset.data"
    assert ws2.sent[0]["payload"]["active"] == "tech"

    ws3 = _FakeWS()
    asyncio.run(server._handle_preset_select(ws3, {"id": "no-such-preset"}))
    assert ws3.sent[0]["action"] == "preset.error"
