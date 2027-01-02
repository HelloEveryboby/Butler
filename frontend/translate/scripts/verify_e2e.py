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
import urllib.parse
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


FRAME_HTML = """<!doctype html>
<html lang="en"><body>
  <p id="fp1">Iframe child text should be translated by its own content script frame.</p>
</body></html>
"""

SHADOW_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Shadow & iframe</title></head>
<body>
<main style="min-height:420px">
  <p id="sp1">Shadow host section should translate paragraphs inside open shadow roots just fine.</p>
  <div id="host"></div>
  <iframe id="frame" src="/frame-child.html" width="620" height="160"></iframe>
</main>
<script>
  const host = document.getElementById("host");
  const root = host.attachShadow({ mode: "open" });
  root.innerHTML = '<p id="shadowp">Paragraph inside a shadow root also needs a bilingual translation block.</p>';
</script>
</body></html>
"""

VIDEO_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>YouTube caption demo</title></head>
<body>
<div class="html5-video-player" style="position:relative;width:800px;height:450px;background:#111">
  <div class="ytp-caption-window-container">
    <span class="ytp-caption-segment">Welcome to the bilingual subtitle demo.</span>
  </div>
</div>
<script>
  setTimeout(() => {
    document.querySelector(".ytp-caption-segment").textContent = "Second caption line appears now.";
  }, 2200);
</script>
</body></html>
"""

IMAGE_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Image translate demo</title></head>
<body>
  <p id="ip1">This paragraph makes the page look like a normal article with enough text for smart scope detection.</p>
  <img id="img1" src="/sample.png" width="320" height="240" alt="sample" />
</body></html>
"""

MEET_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Meet caption demo</title></head>
<body>
<div id="meet-root" style="height:600px;background:#111;color:#fff;padding:20px">
  <div jsname="tgaKEf" class="caption-line" style="font-size:24px">Good morning everyone, let us start the meeting now.</div>
</div>
<script>
setTimeout(() => {
  document.querySelector("[jsname='tgaKEf']").textContent = "Second meeting caption appears for translation.";
}, 2200);
</script>
</body></html>
"""

COMIC_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Comic adapter demo</title></head>
<body>
<main style="min-height:420px">
  <p id="cp1">Comic adaptation page with a large comic panel image for bubble translation testing.</p>
  <img id="content_image_0" class="viewer_img" src="/sample.png" width="320" height="240" alt="comic" />
</main>
</body></html>
"""


def serve_page(
    port: int,
    pdf_path: Path | None = None,
    png_path: Path | None = None,
    scanned_path: Path | None = None,
) -> ThreadingHTTPServer:
    page_body = PAGE_HTML.encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            route = self.path.split("?", 1)[0]
            body = page_body
            content_type = "text/html; charset=utf-8"
            if route == "/shadow.html":
                body = SHADOW_HTML.encode("utf-8")
            elif route == "/frame-child.html":
                body = FRAME_HTML.encode("utf-8")
            elif route == "/video.html":
                body = VIDEO_HTML.encode("utf-8")
            elif route == "/image.html":
                body = IMAGE_HTML.encode("utf-8")
            elif route == "/meet.html":
                body = MEET_HTML.encode("utf-8")
            elif route == "/comic.html":
                body = COMIC_HTML.encode("utf-8")
            elif route == "/sample.pdf" and pdf_path and pdf_path.exists():
                body = pdf_path.read_bytes()
                content_type = "application/pdf"
            elif route == "/scanned.pdf" and scanned_path and scanned_path.exists():
                body = scanned_path.read_bytes()
                content_type = "application/pdf"
            elif route == "/sample.png" and png_path and png_path.exists():
                body = png_path.read_bytes()
                content_type = "image/png"
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):  # 静音
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def make_assets(out_dir: Path) -> tuple[Path, Path, Path]:
    """生成 E2E 用的最小 PDF（reportlab）、PNG（PIL）与扫描件 PDF（无文字层）。"""
    from PIL import Image, ImageDraw
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    pdf_path = out_dir / "sample.pdf"
    c = canvas.Canvas(str(pdf_path), pagesize=(595, 842))
    c.setFont("Helvetica", 14)
    c.drawString(72, 760, "PDF translation keeps the layout and shows bilingual text.")
    c.drawString(72, 736, "The second line belongs to the same paragraph and should follow it.")
    c.setFont("Helvetica-Bold", 18)
    c.drawString(72, 690, "A Separate Heading For The Reader")
    c.showPage()
    c.save()

    png_path = out_dir / "sample.png"
    image = Image.new("RGB", (320, 240), (250, 250, 250))
    draw = ImageDraw.Draw(image)
    draw.rectangle([20, 90, 300, 150], fill=(255, 255, 255), outline=(40, 40, 40))
    draw.text((40, 112), "Hello from image", fill=(10, 10, 10))
    image.save(png_path)

    # 扫描件 PDF：整页只有图片、没有文字层，用来验证 pdf.js 无文本时走 OCR 回填
    scan_png = out_dir / "scan_page.png"
    scan = Image.new("RGB", (800, 1100), (255, 255, 255))
    sdraw = ImageDraw.Draw(scan)
    sdraw.text((70, 120), "Scanned page only image text should go through OCR.", fill=(0, 0, 0))
    scan.save(scan_png)
    scanned_path = out_dir / "scanned.pdf"
    sc = canvas.Canvas(str(scanned_path), pagesize=(595, 842))
    sc.drawImage(ImageReader(str(scan_png)), 0, 0, 595, 842)
    sc.showPage()
    sc.save()
    return pdf_path, png_path, scanned_path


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
    from types import SimpleNamespace

    from package.document.translate_system import ocr as ocr_mod

    class _FakeOcrEngine:
        def recognize_base64(self, data):
            return ocr_mod.OCRResult(
                text="Hello from image",
                confidence=0.99,
                width=320,
                height=240,
                words=[
                    ocr_mod.OCRWord(
                        text="Hello from image",
                        bbox={"x0": 40, "y0": 100, "x1": 280, "y1": 140},
                        confidence=0.99,
                    )
                ],
            )

    # 图片翻译的 OCR 用确定性替身：只验证扩展→后台→后端的完整链路，不赌本机语言包
    ocr_mod.ocr_engine = _FakeOcrEngine()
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


def check_browser(ws_port: int, page_port: int, provider: FakeProvider, asset_dir: Path) -> dict:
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
                "--host-resolver-rules=MAP www.youtube.com 127.0.0.1, MAP meet.google.com 127.0.0.1, MAP www.webtoons.com 127.0.0.1",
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
                    "inputFloat": False,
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

            # 基础页面的批次统计到此为止（后面各场景也会触发独立批次，不计入“同屏合并”）
            result["baseline_batches"] = sum(1 for call in provider.calls if len(call) > 1)
            provider.calls.clear()

            # ───────── 沉浸式增强项自检 ─────────
            immersive: dict = {}
            base = f"http://127.0.0.1:{page_port}"
            ext_id = worker.url.split("/")[2]

            def set_cfg(patch: dict) -> None:
                worker.evaluate("(cfg) => chrome.storage.sync.set(cfg)", patch)

            baseline = {
                "mode": "bilingual",
                "auto": True,
                "style": "minimal",
                "displayMode": "always",
                "position": "below",
                "siteRules": [],
                "floatingBall": True,
                "selectionAuto": True,
                "hoverKey": True,
                "inputFloat": False,
                "subtitleEnabled": True,
                "subtitleAuto": True,
                "subtitleMode": "dual",
                "subtitleOrder": "source-first",
                "subtitleLearning": False,
                "inputMode": "replace",
                "imageEnabled": True,
                "imageHoverButton": True,
                "imageOverlay": True,
                "mangaAuto": False,
                "meetingEnabled": True,
                "meetingAuto": True,
                "meetingShowSource": True,
                "meetingFontSize": 20,
                "pdfOcr": True,
                "target": "zh-CN",
                "minChars": 4,
                "maxBatchChars": 1200,
                "context": False,
                "scope": "smart",
            }
            set_cfg(baseline)
            time.sleep(0.6)

            immersive["float_ball"] = page.query_selector(".butler-float-ball") is not None

            # 新样式：高亮 & 模糊
            set_cfg({"style": "highlight"})
            time.sleep(0.45)
            immersive["highlight_bg"] = page.evaluate(
                "() => getComputedStyle(document.querySelector('#p1 .butler-tr')).backgroundImage"
            )
            set_cfg({"style": "blur"})
            time.sleep(0.45)
            immersive["blur_filter"] = page.evaluate(
                "() => getComputedStyle(document.querySelector('#p1 .butler-tr')).filter"
            )
            set_cfg({"style": "dashed-border"})
            time.sleep(0.45)
            immersive["dashed_border_style"] = page.evaluate(
                "() => getComputedStyle(document.querySelector('#p1 .butler-tr')).borderTopStyle"
            )
            set_cfg({"style": "wavy"})
            time.sleep(0.45)
            immersive["wavy_line_style"] = page.evaluate(
                "() => getComputedStyle(document.querySelector('#p1 .butler-tr')).textDecorationStyle"
            )
            set_cfg({"style": "minimal"})
            time.sleep(0.35)

            # 译文位置：上方 / 下方
            set_cfg({"position": "above"})
            time.sleep(0.5)
            immersive["above_first"] = page.evaluate(
                "() => document.querySelector('#p1').firstElementChild.className"
            )
            set_cfg({"position": "below"})
            time.sleep(0.5)
            immersive["below_first"] = page.evaluate(
                "() => document.querySelector('#p1').firstElementChild.className"
            )

            # 划词即译（自动气泡）
            page.evaluate(
                """() => {
                    const p = document.querySelector('#p2');
                    const walker = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
                    let node = null;
                    let cur = walker.nextNode();
                    while (cur) {
                        if (cur.textContent.includes('Read the')) { node = cur; break; }
                        cur = walker.nextNode();
                    }
                    const range = document.createRange();
                    range.selectNodeContents(node);
                    const sel = window.getSelection();
                    sel.removeAllRanges();
                    sel.addRange(range);
                    p.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }));
                }"""
            )
            page.wait_for_selector(".butler-tr-bubble .butler-tr-bubble-text", timeout=8000)
            time.sleep(0.9)
            immersive["selection_bubble"] = page.inner_text(".butler-tr-bubble-text")
            immersive["selection_has_tools"] = page.query_selector(".butler-tr-bubble-tools") is not None
            page.keyboard.press("Escape")
            time.sleep(0.3)
            immersive["selection_closed"] = page.query_selector(".butler-tr-bubble") is None

            # 输入框双语模式（保留原文 + 追加译文）
            set_cfg({"inputMode": "bilingual"})
            time.sleep(0.4)
            page.click("#input")
            page.fill("#input", "Bilingual input keeps the original sentence")
            for _ in range(3):
                page.keyboard.press(" ")
                time.sleep(0.05)
            time.sleep(1.3)
            immersive["input_bilingual"] = page.input_value("#input")
            set_cfg({"inputMode": "replace"})
            time.sleep(0.3)

            # 输入框实时译文浮窗：停顿后出现，点「替换原文」才修改输入框
            set_cfg({"inputFloat": True})
            time.sleep(0.35)
            page.click("#input")
            page.fill("#input", "Live input float shows translation before replacing the field")
            page.wait_for_selector(".butler-input-float .butler-input-float-target", timeout=12000)
            time.sleep(0.4)
            immersive["input_float_target"] = page.inner_text(".butler-input-float-target")
            immersive["input_float_before_replace"] = page.input_value("#input")
            page.click(".butler-input-float-replace")
            time.sleep(0.4)
            immersive["input_float_replaced"] = page.input_value("#input")
            immersive["input_float_closed"] = page.query_selector(".butler-input-float") is None
            set_cfg({"inputFloat": False})
            time.sleep(0.3)

            # 开放 Shadow DOM + iframe
            page2 = context.new_page()
            page2.goto(base + "/shadow.html", wait_until="load")
            page2.wait_for_selector("#sp1 .butler-tr", timeout=20000)
            page2.locator("#shadowp .butler-tr").first.wait_for(timeout=20000)
            frame = page2.frame_locator("#frame")
            frame.locator("#fp1 .butler-tr").wait_for(timeout=20000)
            immersive["shadow_tr"] = page2.locator("#shadowp .butler-tr").first.inner_text()
            immersive["iframe_tr"] = frame.locator("#fp1 .butler-tr").first.inner_text()
            page2.close()

            # 网站规则：永不翻译 / 总是翻译（覆盖全局 off）
            set_cfg(
                {
                    "siteRules": [{"pattern": "*://127.0.0.1/*", "action": "never"}],
                    "mode": "bilingual",
                    "auto": True,
                }
            )
            time.sleep(0.35)
            page3 = context.new_page()
            page3.goto(page_url, wait_until="load")
            time.sleep(1.5)
            immersive["never_no_tr"] = page3.query_selector("#p1 .butler-tr") is None
            immersive["never_no_ball"] = page3.query_selector(".butler-float-ball") is None
            page3.close()

            set_cfg(
                {
                    "siteRules": [{"pattern": "*://127.0.0.1/*", "action": "auto"}],
                    "mode": "off",
                    "auto": False,
                }
            )
            time.sleep(0.35)
            page4 = context.new_page()
            page4.goto(page_url, wait_until="load")
            page4.wait_for_selector("#p1 .butler-tr", timeout=20000)
            immersive["auto_rule_tr"] = page4.inner_text("#p1 .butler-tr")
            page4.close()

            # 按住 Alt 悬停：无需整页翻译也能即时出当前段译文
            set_cfg({"siteRules": [], "mode": "off", "auto": False})
            time.sleep(0.4)
            page5 = context.new_page()
            page5.goto(page_url, wait_until="load")
            time.sleep(1.1)
            immersive["off_no_tr"] = page5.query_selector("#p1 .butler-tr") is None
            page5.keyboard.down("Alt")
            page5.hover("#p1")
            page5.wait_for_selector("#p1 .butler-tr-preview", timeout=12000)
            immersive["hover_preview"] = page5.inner_text("#p1 .butler-tr-preview")
            page5.keyboard.up("Alt")
            time.sleep(0.45)
            immersive["hover_preview_gone"] = page5.query_selector(".butler-tr-preview") is None
            page5.close()

            set_cfg(baseline)
            time.sleep(0.4)

            # 视频字幕双语（YouTube 适配：本地假播放器 + host-resolver 映射到 www.youtube.com）
            page6 = context.new_page()
            page6.goto(f"http://www.youtube.com:{page_port}/video.html", wait_until="load")
            page6.wait_for_selector(".butler-subtitle-box .butler-subtitle-target", timeout=20000)
            time.sleep(0.9)
            immersive["subtitle_target"] = page6.inner_text(".butler-subtitle-box .butler-subtitle-target")
            immersive["subtitle_hidden_orig"] = page6.evaluate(
                "() => document.querySelector('.ytp-caption-window-container').classList.contains('butler-sub-orig-hidden')"
            )
            time.sleep(2.7)
            immersive["subtitle_source_updated"] = page6.inner_text(".butler-subtitle-box .butler-subtitle-source")
            page6.close()

            # PDF 双语阅读（pdf.js + 本地生成的真实 PDF）
            pdf_page = context.new_page()
            pdf_url = f"chrome-extension://{ext_id}/pdf.html?file=" + urllib.parse.quote(
                f"http://127.0.0.1:{page_port}/sample.pdf", safe=""
            )
            pdf_page.goto(pdf_url, wait_until="load")
            pdf_page.wait_for_selector(".pdf-tr-block .pdf-tr-target", timeout=40000)
            immersive["pdf_target"] = pdf_page.inner_text(".pdf-tr-block .pdf-tr-target")
            immersive["pdf_dual_has_orig"] = pdf_page.query_selector(".pdf-tr-block .pdf-tr-orig") is not None
            pdf_page.select_option("#mode", "translated")
            time.sleep(0.45)
            immersive["pdf_only_no_orig"] = pdf_page.query_selector(".pdf-tr-block .pdf-tr-orig") is None
            pdf_page.close()

            # 图片翻译（悬停「译图」按钮 → OCR + 翻译浮层；OCR 在服务端已替换为确定性替身）
            page7 = context.new_page()
            page7.goto(base + "/image.html", wait_until="load")
            page7.wait_for_selector("#ip1 .butler-tr", timeout=20000)
            page7.hover("#img1")
            page7.wait_for_selector(".butler-img-btn", timeout=8000)
            page7.click(".butler-img-btn")
            page7.wait_for_function(
                "() => { const n = document.querySelector('.butler-img-panel-target'); return n && n.textContent && !n.textContent.includes('识别中'); }",
                timeout=20000,
            )
            immersive["image_target"] = page7.inner_text(".butler-img-panel-target")
            immersive["image_source"] = page7.inner_text(".butler-img-panel-source")
            page7.wait_for_selector(".butler-img-overlay canvas", timeout=12000)
            immersive["image_overlay"] = page7.evaluate(
                """() => {
                    const c = document.querySelector('.butler-img-overlay canvas');
                    const ctx = c.getContext('2d');
                    const data = ctx.getImageData(0, 0, c.width, c.height).data;
                    let alpha = 0;
                    for (let i = 3; i < data.length; i += 4) if (data[i] > 0) alpha += 1;
                    const overlay = document.querySelector('.butler-img-overlay');
                    return { width: c.width, height: c.height, alpha, regions: overlay.dataset.regions || '' };
                }"""
            )
            page7.click(".butler-img-overlay-toggle")
            time.sleep(0.25)
            immersive["image_overlay_original"] = page7.evaluate(
                "() => document.querySelector('.butler-img-overlay').classList.contains('show-original')"
            )
            page7.click(".butler-img-overlay-toggle")
            time.sleep(0.2)
            page7.close()

            # 站点适配表 + 漫画气泡重绘：WEBTOON 适配器（host-resolver 映射到本地测试页）
            page8 = context.new_page()
            page8.goto(f"http://www.webtoons.com:{page_port}/comic.html", wait_until="load")
            page8.wait_for_selector(".butler-manga-bar .butler-manga-translate", timeout=15000)
            immersive["adapter_manga_id"] = page8.eval_on_selector(
                ".butler-manga-bar", "el => el.dataset.adapter || ''"
            )
            page8.click(".butler-manga-translate")
            page8.wait_for_selector(".butler-img-overlay canvas", timeout=15000)
            immersive["manga_overlay_drawn"] = bool(
                page8.eval_on_selector(
                    ".butler-img-overlay", "el => Number(el.dataset.regions || '0')"
                )
            )
            page8.close()

            # 会议同传：Google Meet 适配器读取实时字幕并翻译（host-resolver 映射到本地测试页）
            page9 = context.new_page()
            page9.goto(f"http://meet.google.com:{page_port}/meet.html", wait_until="load")
            page9.wait_for_selector(".butler-meeting-panel .butler-meeting-target", timeout=15000)
            page9.wait_for_function(
                """() => {
                    const n = document.querySelector('.butler-meeting-target');
                    return n && n.textContent.trim().startsWith('译文');
                }""",
                timeout=15000,
            )
            immersive["meeting_target"] = page9.inner_text(".butler-meeting-target")
            immersive["meeting_source"] = page9.inner_text(".butler-meeting-source")
            immersive["meeting_adapter"] = page9.eval_on_selector(
                ".butler-meeting-panel", "el => el.dataset.adapter || ''"
            )
            time.sleep(2.9)
            page9.wait_for_function(
                """() => {
                    const s = document.querySelector('.butler-meeting-source');
                    const t = document.querySelector('.butler-meeting-target');
                    return s && s.textContent.includes('Second meeting') && t && t.textContent.trim().startsWith('译文');
                }""",
                timeout=15000,
            )
            immersive["meeting_updated"] = page9.inner_text(".butler-meeting-source")
            page9.close()

            # 扫描件 PDF OCR：无文字层页面走 translate.image → 按坐标回填译文
            scanned_page = context.new_page()
            scanned_url = f"chrome-extension://{ext_id}/pdf.html?file=" + urllib.parse.quote(
                f"http://127.0.0.1:{page_port}/scanned.pdf", safe=""
            )
            scanned_page.goto(scanned_url, wait_until="load")
            scanned_page.wait_for_selector(".pdf-tr-block .pdf-tr-target", timeout=40000)
            immersive["pdf_ocr_target"] = scanned_page.inner_text(".pdf-tr-block .pdf-tr-target")
            immersive["pdf_ocr_status"] = scanned_page.inner_text("#status")
            scanned_page.close()

            # 设置页：翻译源/预设/术语库/网站规则/文档双语导出
            opt = context.new_page()
            opt.goto(f"chrome-extension://{ext_id}/options.html", wait_until="load")
            opt.wait_for_selector('#provider option[value="google-free"]', state="attached", timeout=15000)
            opt.wait_for_selector('#preset option[value="general"]', state="attached", timeout=15000)
            immersive["option_styles"] = opt.eval_on_selector_all("#style option", "els => els.length")
            immersive["adapters_summary"] = opt.inner_text("#adapters-summary")
            opt.fill("#term-source", "ButlerE2ETerm")
            opt.fill("#term-target", "端到端术语")
            opt.click("#term-add")
            opt.wait_for_function(
                "() => document.querySelector('#term-list').textContent.includes('ButlerE2ETerm')",
                timeout=10000,
            )
            immersive["glossary_added"] = True
            opt.click("#add-rule")
            opt.fill(".rule-row input[type=text]", "*://*.example.org/*")
            opt.click("#save")
            time.sleep(0.6)
            rules = worker.evaluate(
                "() => new Promise((r) => chrome.storage.sync.get(['siteRules'], (v) => r(v.siteRules || [])))"
            )
            immersive["rule_saved"] = any(r.get("pattern") == "*://*.example.org/*" for r in rules)
            doc_file = asset_dir / "notes.txt"
            doc_file.write_text("Butler document export should return a bilingual text file.\n", encoding="utf-8")
            opt.set_input_files("#doc-file", str(doc_file))
            opt.click("#doc-translate")
            opt.wait_for_selector("#doc-download", state="visible", timeout=40000)
            immersive["doc_download"] = opt.inner_text("#doc-download")
            opt.close()

            result["immersive"] = immersive
        finally:
            context.close()

    # 只数“批量”调用（输入框翻译是单条调用，不参与合并统计）
    result["provider_batches"] = sum(1 for call in provider.calls if len(call) > 1)
    return result


def main() -> int:
    ensure_build()
    provider = FakeProvider()
    ws_port, page_port = free_port(), free_port()
    asset_tmp = TemporaryDirectory()
    asset_dir = Path(asset_tmp.name)
    asset_dir.mkdir(parents=True, exist_ok=True)
    pdf_path, png_path, scanned_path = make_assets(asset_dir)
    data_dir = asset_dir / "translate"
    run_server(ws_port, provider, data_dir)
    wait_port(ws_port)
    serve_page(page_port, pdf_path, png_path, scanned_path)

    protocol = asyncio.run(check_protocol(f"ws://127.0.0.1:{ws_port}"))
    print("协议自检通过：", json.dumps(protocol, ensure_ascii=False))

    browser = check_browser(ws_port, page_port, provider, asset_dir)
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
        "同屏批次已合并": browser["baseline_batches"] <= 2,
        "智能模式跳过导航": browser["nav_skipped"],
        "智能模式跳过页脚": browser["footer_skipped"],
        "默认样式无边框": browser["minimal_border"] == "0px",
        "样式切换生效": browser["card_background"] not in ("rgba(0, 0, 0, 0)", "transparent"),
        "悬停前不显示": browser["hover_before"] == "none",
        "悬停后显示": browser["hover_after"] == "block",
        "输入框三击空格翻译": "译文" in browser["input_translated"],
    }
    imm = browser["immersive"]
    checks.update(
        {
            "页面浮球存在": imm["float_ball"],
            "高亮样式生效": "gradient" in imm["highlight_bg"],
            "模糊学习样式生效": "blur" in imm["blur_filter"],
            "虚线边框样式生效": imm["dashed_border_style"] == "dashed",
            "波浪线样式生效": imm["wavy_line_style"] == "wavy",
            "译文可置于原文上方": "butler-tr" in imm["above_first"]
            and "butler-tr-original" in imm["below_first"],
            "划词即译气泡": imm["selection_bubble"].startswith("译文：")
            and imm["selection_has_tools"]
            and imm["selection_closed"],
            "输入框双语保留原文": "Bilingual input keeps" in imm["input_bilingual"]
            and "译文" in imm["input_bilingual"],
            "输入框实时译文浮窗": imm["input_float_target"].startswith("译文：")
            and imm["input_float_before_replace"]
            == "Live input float shows translation before replacing the field"
            and imm["input_float_replaced"].startswith("译文：")
            and imm["input_float_closed"],
            "Shadow DOM 内翻译": imm["shadow_tr"].startswith("译文："),
            "iframe 内翻译": imm["iframe_tr"].startswith("译文："),
            "永不翻译规则生效": imm["never_no_tr"] and imm["never_no_ball"],
            "总是翻译规则覆盖全局": imm["auto_rule_tr"].startswith("译文："),
            "Alt 悬停即时译文": imm["hover_preview"].startswith("译文：")
            and imm["hover_preview_gone"]
            and imm["off_no_tr"],
            "字幕双语译文": imm["subtitle_target"].startswith("译文：") and imm["subtitle_hidden_orig"],
            "字幕跟随更新": "Second caption" in imm["subtitle_source_updated"],
            "PDF 页内译文": imm["pdf_target"].startswith("译文：")
            and imm["pdf_dual_has_orig"]
            and imm["pdf_only_no_orig"],
            "扫描件 PDF OCR 回填": imm["pdf_ocr_target"].startswith("译文：")
            and "OCR" in imm["pdf_ocr_status"],
            "图片翻译浮层": "译文" in imm["image_target"] and "Hello from image" in imm["image_source"],
            "漫画气泡原位重绘": imm["image_overlay"]["width"] == 320
            and imm["image_overlay"]["height"] == 240
            and imm["image_overlay"]["alpha"] > 0
            and imm["image_overlay"]["regions"] == "1"
            and imm["image_overlay_original"],
            "站点适配表漫画站": imm["adapter_manga_id"] == "webtoons" and imm["manga_overlay_drawn"],
            "会议同传字幕翻译": imm["meeting_adapter"] == "google-meet"
            and imm["meeting_target"].startswith("译文：")
            and "Good morning" in imm["meeting_source"]
            and "Second meeting" in imm["meeting_updated"],
            "设置项与站点适配表": imm["option_styles"] >= 24
            and "视频字幕" in imm["adapters_summary"]
            and "漫画" in imm["adapters_summary"]
            and "会议同传" in imm["adapters_summary"]
            and imm["glossary_added"]
            and imm["rule_saved"],
            "文档双语导出": "notes.bilingual.txt" in imm["doc_download"],
        }
    )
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
