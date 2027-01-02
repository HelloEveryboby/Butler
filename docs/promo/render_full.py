#!/usr/bin/env python3
"""Render Butler promo film frames with Playwright + Chromium, then encode with ffmpeg."""
import argparse, base64, glob, http.server, os, socketserver, sys, threading, time
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]  # repo root (docs/promo -> repo)
PAGE = "/docs/promo/promo_full.html"
TOTAL = 120.0
FPS = 30

def find_chromium():
    cands = sorted(glob.glob("/opt/vm/preinstall/ms-playwright/chromium-*/chrome-linux/chrome"))
    if cands:
        return cands[-1]
    return "/usr/local/bin/chromium"

class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

def serve():
    os.chdir(ROOT)
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), QuietHandler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, port

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["preview", "render"])
    ap.add_argument("--out", default="/tmp/butler_promo")
    ap.add_argument("--start", type=float, default=0)
    ap.add_argument("--end", type=float, default=TOTAL)
    ap.add_argument("--times", nargs="*", type=float, default=[])
    ap.add_argument("--workers", type=int, default=1)
    args = ap.parse_args()
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    httpd, port = serve()
    url = f"http://127.0.0.1:{port}{PAGE}"
    exe = find_chromium()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=exe, headless=True, args=["--disable-gpu", "--no-sandbox", "--font-render-hinting=none"])
        page = browser.new_page(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
        page.goto(url, wait_until="load")
        page.wait_for_timeout(500)
        if args.mode == "preview":
            times = args.times or [2, 7, 10.5, 16, 19.5, 25, 29, 34, 37.5, 42, 46, 49, 53, 56]
            for i, t in enumerate(times):
                page.evaluate(f"window.renderAt({t})")
                page.wait_for_timeout(60)
                p = out / f"preview_{i:02d}_{t:05.2f}.jpg"
                page.screenshot(path=str(p), type="jpeg", quality=90)
                print("saved", p, flush=True)
        else:
            frames = out / "frames"; frames.mkdir(exist_ok=True)
            f0 = int(round(args.start * FPS)); f1 = int(round(args.end * FPS))
            t0 = time.time()
            cdp = page.context.new_cdp_session(page)
            for idx, f in enumerate(range(f0, f1)):
                t = f / FPS
                page.evaluate(f"window.renderAt({t})")
                data = cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": 93, "optimizeForSpeed": True})["data"]
                (frames / f"f_{f:05d}.jpg").write_bytes(base64.b64decode(data))
                if idx % 90 == 0:
                    el = time.time() - t0
                    print(f"frame {f}/{f1} t={t:.2f}s elapsed={el:.1f}s", flush=True)
            print(f"done frames {f1-f0} in {time.time()-t0:.1f}s", flush=True)
        browser.close()
    httpd.shutdown()

if __name__ == "__main__":
    main()
