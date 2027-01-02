#!/usr/bin/env python3
"""通用逐帧渲染器：确定性 HTML 分镜 → Playwright/CDP 抓帧（JPEG）。

适用于任意产品宣传片项目（默认在当前目录找 `index.html`，60s / 30fps）。

示例：
  # 在产品宣传片项目目录里：预览若干关键帧（默认均匀取 12 个点）
  python <butler>/skills/builtin/promo_video_director/scripts/render_frames.py preview \
    --root . --page index.html --total 60 --out /tmp/promo_preview

  # 全量渲染（2 核机器建议分两段并行，输出到同一个 --out）
  python .../render_frames.py render \
    --root . --page index.html --total 60 --start 0 --end 30 --out /tmp/promo_frames &
  python .../render_frames.py render \
    --root . --page index.html --total 60 --start 30 --end 60 --out /tmp/promo_frames &
  wait

  # 渲染 Butler 示例成片（120s）
  python .../render_frames.py preview --root . --page docs/promo/promo_full.html --total 120
"""
from __future__ import annotations

import argparse
import base64
import glob
import http.server
import os
import shutil
import socketserver
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

def find_chromium(explicit: str | None = None) -> str:
    if explicit and Path(explicit).exists():
        return explicit
    env = os.environ.get("CHROMIUM_PATH")
    if env and Path(env).exists():
        return env
    patterns = [
        "/opt/vm/preinstall/ms-playwright/chromium-*/chrome-linux/chrome",
        "/root/.cache/ms-playwright/chromium-*/chrome-linux/chrome",
        str(Path.home() / ".cache/ms-playwright/chromium-*/chrome-linux/chrome"),
        "/usr/bin/chromium*",
        "/usr/local/bin/chromium*",
    ]
    for pat in patterns:
        cands = sorted(glob.glob(pat))
        if cands:
            return cands[-1]
    for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable"):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit("未找到 Chromium/Chrome。请用 --chromium 指定，或设置 CHROMIUM_PATH。")


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class ReusableTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def serve(root: Path, directory: Path | None = None) -> tuple[socketserver.TCPServer, int]:
    """不切换进程 cwd 的只读静态服务（directory 默认 root）。"""
    target = str(directory or root)

    def handler(*args, **kwargs):
        return QuietHandler(*args, directory=target, **kwargs)

    httpd = ReusableTCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, port


def main() -> None:
    ap = argparse.ArgumentParser(description="Deterministic HTML promo frame renderer (Playwright + CDP)")
    ap.add_argument("mode", choices=["preview", "render"])
    ap.add_argument("--page", default="index.html", help="相对于 --root 的页面路径（默认 index.html）")
    ap.add_argument("--root", default=".", help="静态服务根目录（默认当前目录）")
    ap.add_argument("--total", type=float, default=60.0, help="成片总时长（秒，默认 60）")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--out", default="/tmp/promo_render")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--end", type=float, default=-1.0)
    ap.add_argument("--times", nargs="*", type=float, default=[])
    ap.add_argument("--chromium", default=None)
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--quality", type=int, default=93)
    args = ap.parse_args()

    root = Path(args.root).resolve()
    if not root.exists():
        raise SystemExit(f"--root 不存在：{root}")
    page_path = args.page if args.page.startswith("/") else "/" + args.page
    page_file = root / page_path.lstrip("/")
    if not page_file.exists():
        raise SystemExit(f"分镜页面不存在：{page_file}")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    end = args.total if args.end < 0 else args.end
    if end > args.total + 1e-6:
        raise SystemExit(f"--end {end} 超出 --total {args.total}")

    httpd, port = serve(root)
    url = f"http://127.0.0.1:{port}{page_path}"
    exe = find_chromium(args.chromium)
    page_errors: list[str] = []

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                executable_path=exe,
                headless=True,
                args=["--disable-gpu", "--no-sandbox", "--font-render-hinting=none"],
            )
            page = browser.new_page(
                viewport={"width": args.width, "height": args.height},
                device_scale_factor=1,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.goto(url, wait_until="load")
            page.wait_for_timeout(500)

            if page_errors:
                raise SystemExit("页面 JS 报错，停止渲染：\n" + "\n".join(page_errors[:10]))

            if args.mode == "preview":
                times = args.times or [
                    round(args.total * (i + 0.5) / 12, 3) for i in range(12)
                ]
                for i, t in enumerate(times):
                    if t < 0 or t > args.total:
                        print(f"跳过超出时长的预览点 t={t}")
                        continue
                    page.evaluate("(t) => window.renderAt(t)", t)
                    page.wait_for_timeout(60)
                    p = out / f"preview_{i:02d}_{t:06.2f}.jpg"
                    page.screenshot(path=str(p), type="jpeg", quality=min(args.quality, 92))
                    print("saved", p, flush=True)
                if page_errors:
                    print("PAGE ERRORS:", page_errors[:10], flush=True)
            else:
                frames = out / "frames"
                frames.mkdir(exist_ok=True)
                f0 = int(round(args.start * args.fps))
                f1 = int(round(end * args.fps))
                t0 = time.time()
                cdp = page.context.new_cdp_session(page)
                for idx, f in enumerate(range(f0, f1)):
                    t = f / args.fps
                    page.evaluate("(t) => window.renderAt(t)", t)
                    data = cdp.send(
                        "Page.captureScreenshot",
                        {"format": "jpeg", "quality": args.quality, "optimizeForSpeed": True},
                    )["data"]
                    (frames / f"f_{f:05d}.jpg").write_bytes(base64.b64decode(data))
                    if idx % 90 == 0:
                        elapsed = time.time() - t0
                        print(f"frame {f}/{f1} t={t:.2f}s elapsed={elapsed:.1f}s", flush=True)
                if page_errors:
                    print("PAGE ERRORS:", page_errors[:10], flush=True)
                print(f"done frames {f1 - f0} in {time.time() - t0:.1f}s -> {frames}", flush=True)
            browser.close()
    finally:
        httpd.shutdown()


if __name__ == "__main__":
    main()
