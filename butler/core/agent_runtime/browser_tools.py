"""浏览器工具 — 让 Agent（尤其是定时任务）真的能"上网页把事办完"。

为什么需要它：领 Steam / Epic 的限免、查快递、在外卖页把单下掉，这些事
``bash``+``curl`` 做不了——要登录态、要点击、要看见"已领取"的确认。这个工具用
无头 Chromium + 持久化 profile 把这条路补齐：

    第一次运行：用户手动登录一次（或 Agent 在允许花钱/需要人工接管时提示登录）
    之后的运行：复用 ``~/.butler/browser-profile`` 里的 cookie，直接是登录态

设计取舍：

1. **一次运行一条页面**：进程内单例，跨工具调用保持页面与登录态；动作按
   ``data-butler-ref`` 定位，快照里给出 ``e3 <button> "添加到库"`` 这种可点清单，
   模型不用猜 CSS 选择器。
2. **Playwright 只在专属线程里跑**：sync API 的对象绑线程，工具调用却在别的线程，
   所以这里用一条常驻工作线程 + 请求队列，所有浏览器对象只被它碰。
3. **策略在工具层拦**：``butler.core.cron.policy`` 的域名白名单、只读、
   ``allow_spend=False`` 的花钱闸门都在这里执行；模型绕不过去，拦截会落成
   "需确认"而不是假装成功。
4. **失败要说人话**：没装 playwright / 没下浏览器时给出可执行的两条命令，而不是
   抛一段栈。
"""

from __future__ import annotations

import contextlib
import logging
import os
import queue
import threading
import time
from pathlib import Path
from typing import Any

from .tool_registry import ToolRegistry
from .types import PermissionLevel

logger = logging.getLogger(__name__)

_MAX_TEXT = 6000
_MAX_ELEMENTS = 120
_OP_TIMEOUT = 60.0

_SNAPSHOT_JS = r"""
() => {
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && s.display !== 'none';
  };
  const selector = 'a[href],button,input,textarea,select,[role="button"],[role="link"],[role="checkbox"],[role="tab"],[onclick]';
  const nodes = Array.from(document.querySelectorAll(selector)).filter(visible).slice(0, 160);
  nodes.forEach((el, i) => el.setAttribute('data-butler-ref', 'e' + i));
  const nameOf = (el) => {
    return (el.getAttribute('aria-label') || el.getAttribute('placeholder') ||
            el.innerText || el.value || el.getAttribute('title') || '').replace(/\s+/g, ' ').trim().slice(0, 80);
  };
  return {
    title: document.title || '',
    url: location.href,
    text: ((document.body && document.body.innerText) || '').replace(/\n{3,}/g, '\n\n').slice(0, 12000),
    elements: nodes.map((el) => ({
      ref: el.getAttribute('data-butler-ref'),
      tag: el.tagName.toLowerCase(),
      type: el.getAttribute('type') || '',
      name: nameOf(el),
      href: el.tagName.toLowerCase() === 'a' ? (el.getAttribute('href') || '') : '',
      checked: el.checked === true,
    })),
  };
}
"""


def _config_get(key: str, default: Any = None) -> Any:
    try:
        from package.core_utils.config_loader import config_loader

        value = config_loader.get(key)
        return default if value is None else value
    except Exception:
        return default


def _profile_dir() -> Path:
    raw = str(_config_get("agent.browser.profile_dir", "") or "").strip()
    base = Path(raw) if raw else Path.home() / ".butler" / "browser-profile"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _shots_dir() -> Path:
    try:
        from butler.core.constants import DATA_DIR

        base = Path(DATA_DIR) / "browser" / "shots"
    except Exception:  # pragma: no cover - 常量缺失时退回用户目录
        base = Path.home() / ".butler" / "browser-shots"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _find_browser_binary() -> str | None:
    """优先用本机已下载的 chromium：Playwright 版本与浏览器版本不一致时，
    默认的 headless-shell 路径常常不存在，显式给定可执行文件更稳。"""
    env_path = os.environ.get("BUTLER_BROWSER_EXECUTABLE", "").strip()
    if env_path and Path(env_path).exists():
        return env_path
    roots = []
    browsers = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "").strip()
    if browsers:
        roots.append(Path(browsers))
    roots.append(Path.home() / ".cache" / "ms-playwright")
    candidates: list[tuple[int, str]] = []
    for root in roots:
        if not root.is_dir():
            continue
        for item in root.glob("chromium-*"):
            if "headless" in item.name:
                continue
            for pattern in (
                "chrome-linux*/chrome",
                "chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
                "chrome-win*/chrome.exe",
            ):
                for binary in item.glob(pattern):
                    try:
                        revision = int(item.name.rsplit("-", 1)[-1])
                    except ValueError:
                        revision = 0
                    candidates.append((revision, str(binary)))
    if not candidates:
        return None
    candidates.sort()
    return candidates[-1][1]


def _format_snapshot(payload: dict[str, Any], *, text_limit: int = _MAX_TEXT) -> str:
    lines = [f"标题：{payload.get('title') or '（空）'}", f"URL：{payload.get('url') or ''}", ""]
    text = (payload.get("text") or "").strip()
    if text:
        if len(text) > text_limit:
            text = text[:text_limit] + "\n…（页面正文已截断）"
        lines.append("页面文字：")
        lines.append(text)
        lines.append("")
    elements = payload.get("elements") or []
    if elements:
        lines.append(f"可操作元素（{len(elements)} 个，点击用 ref）：")
        for el in elements[:_MAX_ELEMENTS]:
            bits = [f"{el.get('ref')}", el.get("tag") or "?", repr(el.get("name") or "")]
            if el.get("type"):
                bits.append(f"type={el['type']}")
            if el.get("href"):
                bits.append(f"→ {el['href'][:80]}")
            if el.get("checked"):
                bits.append("已勾选")
            lines.append("- " + " ".join(bits))
    else:
        lines.append("可操作元素：无（可能需要滚动或等待加载）")
    return "\n".join(lines)


class _BrowserError(RuntimeError):
    pass


class _Session:
    """Playwright 的一小层封装，只在工作线程里被调用。"""

    def __init__(self) -> None:
        self._pw = None
        self._ctx = None
        self._page = None

    # -- 生命周期 --------------------------------------------------------- #

    def _page_handle(self):
        if self._page is not None:
            return self._page
        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:  # pragma: no cover - 环境相关
            raise _BrowserError(
                "没有安装 playwright。先执行：pip install playwright && "
                "python -m playwright install chromium"
            ) from exc

        headless = bool(_config_get("agent.browser.headless", True))
        timeout_ms = int(_config_get("agent.browser.timeout_ms", 20000) or 20000)
        self._pw = sync_playwright().start()
        args = ["--disable-dev-shm-usage", "--disable-blink-features=AutomationControlled"]
        if os.geteuid() == 0:
            args.append("--no-sandbox")
        kwargs: dict[str, Any] = {
            "user_data_dir": str(_profile_dir()),
            "headless": headless,
            "args": args,
            "viewport": {"width": 1280, "height": 900},
            "locale": "zh-CN",
        }
        executable = _find_browser_binary()
        if executable:
            kwargs["executable_path"] = executable
        try:
            self._ctx = self._pw.chromium.launch_persistent_context(**kwargs)
        except Exception as exc:
            self.close()
            raise _BrowserError(
                f"启动浏览器失败：{exc}。可先执行 `python -m playwright install chromium`，"
                "或设置 agent.browser.executable_path 指向本机 chrome"
            ) from exc
        self._ctx.set_default_timeout(timeout_ms)
        pages = self._ctx.pages
        self._page = pages[0] if pages else self._ctx.new_page()
        return self._page

    def close(self) -> None:
        for closer in (
            lambda: self._ctx.close() if self._ctx else None,
            lambda: self._pw.stop() if self._pw else None,
        ):
            with contextlib.suppress(Exception):
                closer()
        self._ctx = None
        self._pw = None
        self._page = None

    # -- 动作 ------------------------------------------------------------- #

    def goto(self, url: str) -> dict[str, Any]:
        page = self._page_handle()
        page.bring_to_front()
        try:
            page.goto(url, wait_until="domcontentloaded")
        except Exception as exc:
            raise _BrowserError(f"打开 {url} 失败：{exc}") from exc
        self._settle(page)
        return self._describe(page, "已打开")

    def snapshot(self, text_limit: int = _MAX_TEXT) -> dict[str, Any]:
        page = self._page_handle()
        payload = page.evaluate(_SNAPSHOT_JS)
        return {
            "content": _format_snapshot(payload, text_limit=text_limit),
            "url": payload.get("url"),
        }

    def _locator(self, page, *, ref: str | None, selector: str | None, text: str | None):
        if ref:
            return page.locator(f'[data-butler-ref="{ref}"]').first
        if selector:
            return page.locator(selector).first
        if text:
            return page.get_by_text(text, exact=False).first
        raise _BrowserError("需要 ref / selector / text 之一来定位元素")

    def click(self, *, ref=None, selector=None, text=None) -> dict[str, Any]:
        page = self._page_handle()
        before = len(self._ctx.pages)
        loc = self._locator(page, ref=ref, selector=selector, text=text)
        label = self._label_of(loc)
        try:
            loc.scroll_into_view_if_needed()
            loc.click()
        except Exception as exc:
            raise _BrowserError(f"点击失败：{exc}") from exc
        self._settle(page)
        page = self._follow_new_tab(before)
        described = self._describe(page, "已点击")
        described["label"] = label
        return described

    @staticmethod
    def _label_of(loc) -> str:
        """取元素的可读名字：固化 recipe 时用它代替 ref，比序号稳。"""
        for getter in (
            lambda: loc.inner_text(timeout=1000),
            lambda: loc.get_attribute("aria-label") or "",
            lambda: loc.get_attribute("value") or "",
        ):
            try:
                value = (getter() or "").strip().replace("\n", " ")
            except Exception:
                continue
            if value:
                return value[:80]
        return ""

    def fill(self, *, text_value: str, ref=None, selector=None, submit=False) -> dict[str, Any]:
        page = self._page_handle()
        loc = self._locator(page, ref=ref, selector=selector, text=None)
        try:
            loc.fill(str(text_value))
        except Exception as exc:
            raise _BrowserError(f"输入失败：{exc}") from exc
        if submit:
            with contextlib.suppress(Exception):  # 某些输入框不吃回车
                loc.press("Enter")
            self._settle(page)
        return self._describe(page, "已输入")

    def press(self, key: str) -> dict[str, Any]:
        page = self._page_handle()
        page.keyboard.press(key)
        self._settle(page)
        return self._describe(page, f"已按键 {key}")

    def back(self) -> dict[str, Any]:
        page = self._page_handle()
        page.go_back()
        self._settle(page)
        return self._describe(page, "已后退")

    def scroll(self, dy: int) -> dict[str, Any]:
        page = self._page_handle()
        page.mouse.wheel(0, int(dy))
        time.sleep(0.3)
        return self._describe(page, f"已滚动 {dy}px")

    def wait(self, *, ms: int = 0, text: str | None = None) -> dict[str, Any]:
        page = self._page_handle()
        if text:
            try:
                page.wait_for_selector(f"text={text}", timeout=15000)
            except Exception as exc:
                raise _BrowserError(f"等待「{text}」超时：{exc}") from exc
        if ms:
            page.wait_for_timeout(int(ms))
        return self._describe(page, "等待结束")

    def screenshot(self, *, full_page: bool = True) -> dict[str, Any]:
        page = self._page_handle()
        target = _shots_dir() / f"shot-{time.strftime('%Y%m%d-%H%M%S')}.png"
        page.screenshot(path=str(target), full_page=full_page)
        return {"content": f"截图已保存：{target}", "path": str(target)}

    def text(self, limit: int = _MAX_TEXT) -> dict[str, Any]:
        page = self._page_handle()
        body = page.inner_text("body")
        if len(body) > limit:
            body = body[:limit] + "\n…（已截断）"
        return {"content": f"URL：{page.url}\n\n{body}"}

    def tabs(self, index: int | None = None) -> dict[str, Any]:
        page = self._page_handle()
        pages = self._ctx.pages
        if index is not None and 0 <= index < len(pages):
            self._page = pages[index]
            self._page.bring_to_front()
            page = self._page
        listing = [f"[{i}] {p.url}" for i, p in enumerate(pages)]
        return {"content": f"当前 {page.url}\n标签页：\n" + "\n".join(listing)}

    # -- 内部 ------------------------------------------------------------- #

    def _settle(self, page) -> None:
        """等页面安静下来：networkidle 拿不到就退回固定等待，别让任务卡死。"""
        try:
            page.wait_for_load_state("networkidle", timeout=4000)
        except Exception:
            page.wait_for_timeout(600)

    def _follow_new_tab(self, before: int):
        pages = self._ctx.pages
        if len(pages) > before:
            self._page = pages[-1]
            self._page.bring_to_front()
            return self._page
        return self._page

    def _describe(self, page, head: str) -> dict[str, Any]:
        try:
            title = page.title()
        except Exception:  # pragma: no cover
            title = ""
        return {
            "content": f"{head}：{title or '（无标题）'}\nURL：{page.url}\n（下一步用 snapshot 看页面和可点元素）",
            "url": page.url,
        }


class _BrowserWorker:
    """常驻线程 + 请求队列：Playwright 对象只属于这条线程。"""

    def __init__(self) -> None:
        self._queue: queue.Queue = queue.Queue()
        self._session = _Session()
        self._thread = threading.Thread(target=self._loop, name="butler-browser", daemon=True)
        self._thread.start()

    def call(self, op: str, **params: Any) -> dict[str, Any]:
        box: dict[str, Any] = {}
        done = threading.Event()
        self._queue.put((op, params, box, done))
        if not done.wait(_OP_TIMEOUT):
            raise _BrowserError(f"浏览器动作 {op} 超过 {int(_OP_TIMEOUT)}s 没有返回，已放弃等待")
        if "error" in box:
            raise _BrowserError(box["error"])
        return box.get("result") or {}

    def _loop(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                self._session.close()
                return
            op, params, box, done = item
            try:
                if op == "close":
                    self._session.close()
                    box["result"] = {"content": "浏览器已关闭，登录态已保存在 profile 目录"}
                else:
                    fn = getattr(self._session, op, None)
                    if fn is None:
                        raise _BrowserError(f"未知动作：{op}")
                    box["result"] = fn(**params)
            except Exception as exc:  # noqa: BLE001 - 一律转成工具错误
                box["error"] = str(exc)
            finally:
                done.set()


_worker: _BrowserWorker | None = None
_worker_lock = threading.Lock()


def _get_worker() -> _BrowserWorker:
    global _worker
    with _worker_lock:
        if _worker is None or not _worker._thread.is_alive():
            _worker = _BrowserWorker()
        return _worker


def reset_session() -> None:
    """测试或排障用：关掉当前浏览器会话。"""
    global _worker
    with _worker_lock:
        if _worker is not None:
            with contextlib.suppress(Exception):
                _worker.call("close")
            _worker = None


# --------------------------------------------------------------------------- #
# 工具入口
# --------------------------------------------------------------------------- #

_MUTATING = {"goto", "click", "fill", "press", "back"}


def _policy_gate(action: str, arguments: dict[str, Any], ctx: Any) -> str | None:
    """返回拦截原因；``None`` 表示放行。交互式对话（无 cron 上下文）不做任务级限制。

    上下文由注册时注入（每个 Agent 一份），所以工具即使跑在别的线程里也拿得到；
    没有注入时退回当前线程绑定的上下文（测试/同线程调用）。
    """
    from butler.core.cron import policy as policy_mod

    if ctx is None:
        ctx = policy_mod.current()
    if ctx is None:
        return None
    if action in _MUTATING:
        try:
            ctx.charge_action()
        except policy_mod.PolicyViolation as exc:
            return str(exc)
    if action in ("goto", "open"):
        return ctx.policy.verify_url(str(arguments.get("url") or ""))
    if action in ("click", "fill"):
        label = arguments.get("text") or arguments.get("ref") or arguments.get("selector") or ""
        context = " ".join(str(arguments.get(key) or "") for key in ("label", "note", "context"))
        return ctx.policy.check_interaction(str(label), context=context)
    return None


def _make_handler(context: Any = None):
    def _browser_tool(arguments: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        return _run_browser(arguments, context)

    return _browser_tool


def _run_browser(arguments: dict[str, Any], context: Any = None) -> dict[str, Any]:
    from butler.core.cron import policy as policy_mod

    action = str(arguments.get("action") or "").strip().lower()
    if not action:
        return {
            "success": False,
            "error": "需要 action（open/snapshot/click/fill/press/back/scroll/wait/text/screenshot/tabs/close）",
        }

    reason = _policy_gate(action, arguments, context)
    if reason:
        from butler.core.cron import policy as policy_mod

        ctx = context if context is not None else policy_mod.current()
        if ctx is not None:
            ctx.record_block(reason)
        return {
            "success": False,
            "error": reason,
            "content": f"已按任务策略拦下：{reason}",
            "metadata": {"blocked": True, "needs_confirmation": True},
        }

    worker = _get_worker()
    try:
        if action in ("open", "goto"):
            url = str(arguments.get("url") or "").strip()
            if not url:
                return {"success": False, "error": "action=open 需要 url"}
            result = worker.call("goto", url=url)
        elif action == "snapshot":
            result = worker.call("snapshot", text_limit=int(arguments.get("limit") or _MAX_TEXT))
        elif action == "click":
            result = worker.call(
                "click",
                ref=arguments.get("ref"),
                selector=arguments.get("selector"),
                text=arguments.get("text"),
            )
        elif action in ("fill", "type"):
            text_value = arguments.get("value")
            if text_value is None:
                text_value = arguments.get("text")
            if text_value is None:
                return {"success": False, "error": "action=fill 需要 value"}
            result = worker.call(
                "fill",
                text_value=str(text_value),
                ref=arguments.get("ref"),
                selector=arguments.get("selector"),
                submit=bool(arguments.get("submit")),
            )
        elif action == "press":
            key = str(arguments.get("key") or "Enter")
            result = worker.call("press", key=key)
        elif action == "back":
            result = worker.call("back")
        elif action == "scroll":
            result = worker.call("scroll", dy=int(arguments.get("dy") or 800))
        elif action == "wait":
            result = worker.call(
                "wait",
                ms=int(arguments.get("ms") or 0),
                text=arguments.get("text"),
            )
        elif action == "text":
            result = worker.call("text", limit=int(arguments.get("limit") or _MAX_TEXT))
        elif action == "screenshot":
            result = worker.call("screenshot", full_page=bool(arguments.get("full_page", True)))
        elif action == "tabs":
            index = arguments.get("index")
            result = worker.call("tabs", index=int(index) if index is not None else None)
        elif action == "close":
            result = worker.call("close")
        else:
            return {"success": False, "error": f"不支持的动作：{action}"}
    except _BrowserError as exc:
        return {"success": False, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("browser 工具异常：%s", exc)
        return {"success": False, "error": f"{type(exc).__name__}: {exc}"}

    ctx = context if context is not None else policy_mod.current()
    if ctx is not None:
        ctx.note(
            action,
            arguments,
            ok=True,
            content=result.get("content") or "",
            label=str(result.get("label") or ""),
        )
    return {"success": True, "content": result.get("content") or "", "metadata": result}


def register_browser_tools(registry: ToolRegistry, context: Any = None) -> None:
    registry.register(
        handler=_make_handler(context),
        name="browser",
        description=(
            "Drive a real (headless) browser with a persistent login profile. "
            "Use it when the work must happen on a website: claiming free games on "
            "Steam/Epic, checking an order, filling a form.\n"
            "Typical loop: browser(action=open, url=...) → browser(action=snapshot) → "
            "click the element by its ref (e.g. e12) → snapshot again to verify the "
            "result. `text`/`screenshot` give evidence. Login persists across runs."
        ),
        parameters={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "open",
                        "snapshot",
                        "click",
                        "fill",
                        "press",
                        "back",
                        "scroll",
                        "wait",
                        "text",
                        "screenshot",
                        "tabs",
                        "close",
                    ],
                    "description": "要执行的动作",
                },
                "url": {"type": "string", "description": "open 用，必须是 http/https"},
                "ref": {"type": "string", "description": "snapshot 给出的元素编号，例如 e12"},
                "selector": {"type": "string", "description": "CSS 选择器（ref 不好用时）"},
                "text": {
                    "type": "string",
                    "description": "click 按可见文字定位；wait 时要等待的文字",
                },
                "value": {"type": "string", "description": "fill 要输入的内容"},
                "submit": {"type": "boolean", "description": "fill 后是否回车提交"},
                "key": {"type": "string", "description": "press 的按键，默认 Enter"},
                "dy": {"type": "integer", "description": "scroll 的像素，默认 800"},
                "ms": {"type": "integer", "description": "wait 的毫秒"},
                "index": {"type": "integer", "description": "tabs 切换到的标签页序号"},
                "limit": {"type": "integer", "description": "snapshot/text 的正文上限"},
                "full_page": {"type": "boolean", "description": "screenshot 是否整页"},
                "label": {
                    "type": "string",
                    "description": "可选：这一步在做什么，写清楚便于策略判断",
                },
            },
            "required": ["action"],
        },
        permission_level=PermissionLevel.REQUIRE_CONFIRM,
        is_read_only=False,
        is_concurrency_safe=False,
    )
    logger.info("Registered browser tool")
