"""扩展端到端自检：真后端 + 真浏览器。

它验证三件“看起来能用、其实最容易坏”的事：

1. **协议**：`translate.batch` 顺序稳定、空串直通、`translate.begin` 不阻断翻译；
2. **注入**：段落级 `.butler-tr` 真的插到了原文后面，`<pre>` 与 `translate=no` 没被动；
3. **模式**：双语 / 仅译文 / 关闭三态由 `html` 上的 class 驱动，不用重翻。

跑法（需要有图形环境，Linux 上用 xvfb）：
    xvfb-run -a python3 frontend/translate/scripts/verify_e2e.py
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

EXT_DIR = Path(__file__).resolve().parents[1]
ENTRY = EXT_DIR / "dist" / "content.js"

WORD_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9_+\-]*\b")
KEEP = {"Butler", "GPT", "OpenAI"}


def ensure_build() -> None:
    """扩展源码是 TypeScript：跑自检前先编到 dist，已是最新就跳过。"""
    src = EXT_DIR / "src"
    newest = max((p.stat().st_mtime for p in src.rglob("*.ts")), default=0.0)
    if ENTRY.exists() and ENTRY.stat().st_mtime >= newest:
        return
    tsc = EXT_DIR / "node_modules" / ".bin" / "tsc"
    if not tsc.exists():
        found = shutil.which("tsc")
        if not found:
            raise SystemExit("找不到 tsc：先在 frontend/translate 下跑 npm install")
        tsc = Path(found)
    print(f"编译扩展：{tsc} -p tsconfig.json")
    subprocess.run([str(tsc), "-p", "tsconfig.json"], cwd=EXT_DIR, check=True)


def fake_translation(text: str) -> str:
    """假译文：保留专名，其余拉丁词换中文占位——能通过后端可信度门禁。"""
    body = WORD_RE.sub(lambda m: m.group(0) if m.group(0) in KEEP else "词", text)
    return "译文：" + body


class FakeProvider:
    """直接替换掉真实 provider，避免测试依赖任何 API Key。"""

    name = "fake-provider"

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.extras = None
        self.fewshot: list = []

    def translate(self, text, from_lang, to_lang):
        self.calls.append([text])
        return fake_translation(text)

    def translate_batch(self, texts, from_lang, to_lang):
        self.calls.append(list(texts))
        return [fake_translation(t) if t.strip() else t for t in texts]

    def chat(self, system_prompt, user_prompt):
        return json.dumps(
            {"summary": "测试文档", "terms": [{"source": "Butler", "target": "巴特勒"}]}
        )

    def set_prompt_extras(self, extras):
        self.extras = extras

    def set_fewshot(self, pairs):
        self.fewshot = list(pairs or [])


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


PAGE_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Butler Translate E2E</title></head>
<body>
  <h1>Butler Translate smoke test</h1>
  <p id="p1">This paragraph should be translated and kept in place, with the original on top.</p>
  <p id="p2">Read the <a href="https://example.com/docs">docs page</a> before you run the agent.</p>
  <pre id="code">const answer = 42; // must not be translated</pre>
  <p id="skip" translate="no">Do not translate this sentence at all.</p>
  <ul><li id="li1">List items should also get a translation block inside them.</li></ul>
  <nav><p id="navp">Navigation labels should be skipped in smart mode, because they are chrome.</p></nav>
  <footer><p id="footp">Footer text should also be skipped in smart mode for the same reason.</p></footer>
  <textarea id="input" style="width:100%;height:60px">Translate this input text</textarea>
</body></html>
"""


def serve_page(port: int) -> ThreadingHTTPServer:
    body = PAGE_HTML.encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):  # 静音
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


async def check_protocol(ws_url: str) -> dict:
    """先不管浏览器，直接把协议跑一遍。"""
    import websockets

    async with websockets.connect(ws_url) as ws:
        await ws.send(
            json.dumps(
                {
                    "action": "translate.batch",
                    "payload": {
                        "id": "b1",
                        "texts": ["Hello world", "", "Read docs"],
                        "to": "zh-CN",
                    },
                },
                ensure_ascii=False,
            )
        )
        reply = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
        assert reply["action"] == "translate.batch.result", reply
        translations = reply["payload"]["translations"]
        assert len(translations) == 3, translations
        assert translations[1] == "", translations
        assert translations[0].startswith("译文："), translations

        await ws.send(
            json.dumps(
                {
                    "action": "translate.begin",
                    "payload": {"id": "c1", "text": "Butler Translate smoke test", "to": "zh-CN"},
                },
                ensure_ascii=False,
            )
        )
        reply = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
        assert reply["action"] == "translate.begin.result", reply
        return {"batch": translations, "terms": reply["payload"].get("terms", [])}


def run_server(port: int, provider: FakeProvider, data_dir: Path):
    from package.document.translate_system.config import TranslateSystemConfig
    from package.document.translate_system.engine import TranslationSystem
    from package.document.translate_system.server import TranslationBHPServer

    logging.getLogger("websockets").setLevel(logging.CRITICAL)
    # 独立数据目录：不读上一次的缓存，批次调用次数才是真实值
    system = TranslationSystem(TranslateSystemConfig(data_dir=str(data_dir)))
    system._provider = provider  # 替换成不花 token 的假 provider
    server = TranslationBHPServer(system, host="127.0.0.1", port=port)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    return server


def wait_port(port: int, timeout: float = 15.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise RuntimeError(f"端口 {port} 没起来")


def find_chromium() -> str | None:
    """优先用环境里已装的 Chromium（本机 preinstall 路径不一定跟 playwright 版本对齐）。"""
    env = os.environ.get("BUTLER_CHROMIUM")
    if env and Path(env).exists():
        return env
    for base in ("/opt/vm/preinstall/ms-playwright", str(Path.home() / ".cache/ms-playwright")):
        root = Path(base)
        if not root.exists():
            continue
        for candidate in sorted(root.glob("chromium-*/chrome-linux/chrome"), reverse=True):
            return str(candidate)
    return None


def check_browser(ws_port: int, page_port: int, provider: FakeProvider) -> dict:
    from playwright.sync_api import sync_playwright

    page_url = f"http://127.0.0.1:{page_port}/page.html"
    result: dict = {}

    with TemporaryDirectory() as profile, sync_playwright() as pw:
        context = pw.chromium.launch_persistent_context(
            profile,
            headless=False,
            executable_path=find_chromium(),
            args=[
                f"--disable-extensions-except={EXT_DIR}",
                f"--load-extension={EXT_DIR}",
                "--no-first-run",
            ],
        )
        try:
            worker = (
                context.service_workers[0]
                if context.service_workers
                else context.wait_for_event("serviceworker", timeout=15000)
            )
            worker.evaluate(
                """(cfg) => chrome.storage.sync.set(cfg)""",
                {
                    "wsUrl": f"ws://127.0.0.1:{ws_port}",
                    "mode": "bilingual",
                    "auto": True,
                    "target": "zh-CN",
                    "minChars": 4,
                    "maxBatchChars": 1200,
                    "context": False,
                    "style": "minimal",
                    "displayMode": "always",
                    "scope": "smart",
                },
            )

            page = context.new_page()
            page.goto(page_url, wait_until="load")
            page.wait_for_selector("#p1 .butler-tr", timeout=20000)

            result["p1"] = page.inner_text("#p1 .butler-tr")
            result["p2_html"] = page.inner_html("#p2 .butler-tr")
            result["code_untouched"] = page.query_selector("#code .butler-tr") is None
            result["skip_untouched"] = page.query_selector("#skip .butler-tr") is None
            result["li_inside"] = page.query_selector("#li1 .butler-tr") is not None
            result["nav_skipped"] = page.query_selector("#navp .butler-tr") is None
            result["footer_skipped"] = page.query_selector("#footp .butler-tr") is None
            result["minimal_border"] = page.evaluate(
                "() => getComputedStyle(document.querySelector('#p1 .butler-tr')).borderLeftWidth"
            )

            # 输入框三击空格翻译
            page.click("#input")
            page.fill("#input", "Translate this input text")
            for _ in range(3):
                page.keyboard.press(" ")
                time.sleep(0.05)
            time.sleep(1.2)
            result["input_translated"] = page.input_value("#input")

            # 换样式：浅底色块应真的有背景色
            worker.evaluate("() => chrome.storage.sync.set({style: 'card'})")
            time.sleep(0.5)
            result["card_background"] = page.evaluate(
                "() => getComputedStyle(document.querySelector('#p1 .butler-tr')).backgroundColor"
            )
            worker.evaluate("() => chrome.storage.sync.set({style: 'minimal'})")

            # 悬停显示模式：不 hover 时不可见，hover 后出现
            worker.evaluate("() => chrome.storage.sync.set({displayMode: 'hover'})")
            time.sleep(0.5)
            result["hover_before"] = page.evaluate(
                "() => getComputedStyle(document.querySelector('#p1 .butler-tr')).display"
            )
            page.hover("#p1")
            time.sleep(0.3)
            result["hover_after"] = page.evaluate(
                "() => getComputedStyle(document.querySelector('#p1 .butler-tr')).display"
            )
            worker.evaluate("() => chrome.storage.sync.set({displayMode: 'always'})")
            time.sleep(0.3)

            shot_dir = os.environ.get("SHOT_DIR")
            if shot_dir:
                Path(shot_dir).mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(Path(shot_dir) / "bilingual.png"), full_page=True)

            # 仅译文：原文应被 CSS 收起
            worker.evaluate("() => chrome.storage.sync.set({mode: 'translated'})")
            time.sleep(0.6)
            result["only_mode_display"] = page.evaluate(
                "() => getComputedStyle(document.querySelector('#p1 .butler-tr-original')).display"
            )
            result["only_mode_translated_display"] = page.evaluate(
                "() => getComputedStyle(document.querySelector('#p1 .butler-tr')).display"
            )
            if shot_dir:
                page.mouse.move(2, 2)  # 鼠标挪开，别把「偷看原文」拍进去
                time.sleep(0.3)
                page.screenshot(path=str(Path(shot_dir) / "translated-only.png"), full_page=True)

            # 关闭：译文整体隐藏，但不丢 DOM
            worker.evaluate("() => chrome.storage.sync.set({mode: 'off'})")
            time.sleep(0.6)
            result["off_mode_display"] = page.evaluate(
                "() => getComputedStyle(document.querySelector('#p1 .butler-tr')).display"
            )
            result["off_mode_dom_kept"] = page.query_selector("#p1 .butler-tr") is not None
        finally:
            context.close()

    # 只数“批量”调用（输入框翻译是单条调用，不参与合并统计）
    result["provider_batches"] = sum(1 for call in provider.calls if len(call) > 1)
    return result


def main() -> int:
    ensure_build()
    provider = FakeProvider()
    ws_port, page_port = free_port(), free_port()
    data_dir = Path(TemporaryDirectory().name) / "translate"
    run_server(ws_port, provider, data_dir)
    wait_port(ws_port)
    serve_page(page_port)

    protocol = asyncio.run(check_protocol(f"ws://127.0.0.1:{ws_port}"))
    print("协议自检通过：", json.dumps(protocol, ensure_ascii=False))

    browser = check_browser(ws_port, page_port, provider)
    print("浏览器自检：", json.dumps(browser, ensure_ascii=False, indent=2))

    checks = {
        "译文已注入": browser["p1"].strip().startswith("译文："),
        "段内链接被保留": "<a" in browser["p2_html"],
        "pre 未被翻": browser["code_untouched"],
        "translate=no 被尊重": browser["skip_untouched"],
        "li 内联注入": browser["li_inside"],
        "仅译文收原文": browser["only_mode_display"] == "none",
        "仅译文显译文": browser["only_mode_translated_display"] == "block",
        "关闭后隐藏": browser["off_mode_display"] == "none",
        "关闭不丢 DOM": browser["off_mode_dom_kept"],
        "同屏批次已合并": browser["provider_batches"] <= 2,
        "智能模式跳过导航": browser["nav_skipped"],
        "智能模式跳过页脚": browser["footer_skipped"],
        "默认样式无边框": browser["minimal_border"] == "0px",
        "样式切换生效": browser["card_background"] not in ("rgba(0, 0, 0, 0)", "transparent"),
        "悬停前不显示": browser["hover_before"] == "none",
        "悬停后显示": browser["hover_after"] == "block",
        "输入框三击空格翻译": "译文" in browser["input_translated"],
    }
    failed = [name for name, ok in checks.items() if not ok]
    for name, ok in checks.items():
        print(("  ✓ " if ok else "  ✗ ") + name)
    if failed:
        print(f"\n{len(failed)} 项未通过")
        return 1
    print("\n全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
