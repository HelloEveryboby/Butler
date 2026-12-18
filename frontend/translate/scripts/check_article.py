"""拿真实文章跑一遍扩展，量「翻到了没、翻坏了没」，并出截图。

它不评判译文好不好——那是模型的事；这里量的是扩展在真实页面上最容易出问题的几项：

- **覆盖率**：正文里够长的段落，有多少拿到了译文；
- **结构**：`<pre>/<code>` 有没有被碰、段内链接是不是还在、占位符 `⟦n⟧` 有没有漏到页面上；
- **规模**：几批、每批多少字符、耗时多少（决定长文会不会卡）。

用法：
    xvfb-run -a python3 frontend/translate/scripts/check_article.py \
        --url https://example.com/post --out /tmp/article-check

默认用不花钱的占位 provider（`--engine stub`）验证版面；配好真实模型后加
`--engine config`，同一个脚本量的就是真译文下的覆盖率。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))

from verify_e2e import (  # noqa: E402
    EXT_DIR,
    FakeProvider,
    ensure_build,
    find_chromium,
    free_port,
    run_server,
    wait_port,
)

PROBE = """
() => {
  const root = document.querySelector('article, main, [role=main], #content, .post, body');
  const BLOCK = 'p,li,h1,h2,h3,h4,h5,h6,blockquote,figcaption,td,dd';
  const all = [...root.querySelectorAll(BLOCK)].filter(
    (el) => !el.closest('.butler-tr') && !el.closest('pre') && !el.closest('nav,aside,footer')
  );
  const long = all.filter((el) => (el.textContent || '').trim().length >= 40);
  const tr = [...document.querySelectorAll('.butler-tr')];
  const runs = [...document.querySelectorAll('[data-butler-run]')];
  const runText = (el) => {
    const original = el.querySelector(':scope > .butler-tr-original');
    return ((original || el).textContent || '').trim();
  };
  const longRuns = runs.filter((el) => runText(el).length >= 40);
  const done = [...document.querySelectorAll('[data-butler-done]')];
  const failed = [...document.querySelectorAll('[data-butler-failed]')];
  return {
    bodyChars: (root.innerText || '').length,
    blocks: all.length,
    longBlocks: long.length,
    runs: runs.length,
    longRuns: longRuns.length,
    translated: done.length,
    failed: failed.length,
    // 长段落里没翻到的（正文漏翻的直观指标）
    // 块里套着块时，外层块由里层翻掉也算覆盖，否则覆盖率会被误判成漏翻
    translatedLong:
      long.filter((el) => el.dataset.butlerDone || el.querySelector('[data-butler-done]')).length +
      longRuns.filter((el) => el.dataset.butlerDone).length,
    untranslatedLong:
      long.filter((el) => !el.dataset.butlerDone && !el.querySelector('[data-butler-done]')).length +
      longRuns.filter((el) => !el.dataset.butlerDone).length,
    placeholderLeak: tr.filter((n) => n.textContent.includes('\u27e6')).length,
    linksInOriginal: document.querySelectorAll('.butler-tr-original a').length,
    translatedWithLinks: tr.filter((n) => n.querySelector('a')).length,
    preTouched: [...document.querySelectorAll('pre, code')].some((n) => n.querySelector('.butler-tr')),
    emptyTranslations: tr.filter((n) => !n.textContent.trim()).length,
    mode: document.documentElement.className,
  };
}
"""


def run_real_server(port: int, data_dir: Path):
    """用 Butler 自己配置的翻译源（需要真实 key），量出来的就是真译文。"""
    import logging
    import threading

    from package.document.translate_system.config import TranslateSystemConfig
    from package.document.translate_system.engine import TranslationSystem
    from package.document.translate_system.server import TranslationBHPServer

    logging.getLogger("websockets").setLevel(logging.CRITICAL)
    system = TranslationSystem(TranslateSystemConfig(data_dir=str(data_dir)))
    server = TranslationBHPServer(system, host="127.0.0.1", port=port)
    threading.Thread(target=server.run, daemon=True).start()
    return server


def check(url: str, out_dir: Path, engine: str) -> dict:
    from playwright.sync_api import sync_playwright

    ws_port = free_port()
    data_dir = Path(TemporaryDirectory().name) / "translate"
    provider: FakeProvider | None = None
    if engine == "config":
        run_real_server(ws_port, data_dir)
    else:
        provider = FakeProvider()
        run_server(ws_port, provider, data_dir)
    wait_port(ws_port)

    stats: dict = {"url": url, "engine": engine}
    started = time.time()

    with TemporaryDirectory() as profile, sync_playwright() as pw:
        context = pw.chromium.launch_persistent_context(
            profile,
            headless=False,
            executable_path=find_chromium(),
            viewport={"width": 1180, "height": 900},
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
                    "scope": "smart",
                    "style": "minimal",
                    "displayMode": "always",
                    "context": True,
                },
            )
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(2500)
            # 一路滚到底：懒翻由滚动触发，只滚几屏量出来的覆盖率会偏低
            for _ in range(80):
                before = page.evaluate("() => window.scrollY")
                page.mouse.wheel(0, 1200)
                page.wait_for_timeout(450)
                after = page.evaluate("() => window.scrollY")
                at_bottom = page.evaluate(
                    "() => window.scrollY + window.innerHeight >= document.body.scrollHeight - 2"
                )
                if at_bottom and after == before:
                    break
            page.wait_for_timeout(3000)
            page.mouse.wheel(0, -20000)
            page.wait_for_timeout(500)

            stats.update(page.evaluate(PROBE))
            stats["seconds"] = round(time.time() - started, 1)
            if provider is not None:
                stats["calls"] = len(provider.calls)
                stats["chars"] = sum(len("".join(call)) for call in provider.calls)
            candidates = stats.get("longBlocks", 0) + stats.get("longRuns", 0)
            if candidates:
                stats["coverage"] = round(stats.get("translatedLong", 0) / candidates, 3)

            out_dir.mkdir(parents=True, exist_ok=True)
            name = url.split("//")[-1].split("/")[0].replace(".", "-")
            page.screenshot(path=str(out_dir / f"{name}.png"))
            (out_dir / f"{name}.html").write_text(page.content(), encoding="utf-8")
        finally:
            context.close()
    return stats


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", default="/tmp/article-check")
    parser.add_argument("--engine", choices=("stub", "config"), default="stub")
    args = parser.parse_args()

    ensure_build()
    stats = check(args.url, Path(args.out), args.engine)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
