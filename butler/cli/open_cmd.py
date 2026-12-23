"""``butler open`` —— 一条命令打开面板。

设计要点：
    - 令牌放在 URL 片段（``#t=...``）里。片段不会随请求发到服务端，也不会进访问日志。
    - 地址只打印一次，最后一行才是完整链接，方便截屏分享时避开。
    - 先探一下 /healthz，服务没起就直说，而不是打开一个白屏。
"""

from __future__ import annotations

import contextlib
import ssl
import urllib.error
import urllib.request
import webbrowser


def _settings() -> dict:
    from butler.core.api import load_gateway_settings

    return load_gateway_settings()


def _base_url(settings: dict) -> str:
    host = str(settings.get("host") or "127.0.0.1")
    if host in ("0.0.0.0", "::"):
        host = "127.0.0.1"
    scheme = "https" if settings.get("use_ssl") else "http"
    port = int(settings.get("port") or 5001)
    return f"{scheme}://{host}:{port}"


def _alive(base: str) -> bool:
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        with urllib.request.urlopen(f"{base}/healthz", timeout=1.5, context=context) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def run_open(print_only: bool = False, path: str = "/ui/app/", refresh_token: bool = False) -> int:
    from butler.core.api_token import TOKEN_FILE, ensure_api_token

    if not path.startswith("/"):
        path = "/" + path
    if not path.endswith("/"):
        path += "/"

    settings = _settings()
    base = _base_url(settings)
    token = ensure_api_token(refresh=refresh_token)
    url = f"{base}{path}#t={token}"

    print()
    print("  Butler 面板 · 今日 / 对话 / 活动 / 记忆 / 账单")
    print(f"  地址：{base}{path}")
    print(f"  令牌：{TOKEN_FILE}（0600，仅本机可读）")
    if not _alive(base):
        print()
        print(
            "  ⚠ 网关还没起来。先在另一个终端跑 `butler tui`（或 `butler tui --headless`），再回来执行本命令。"
        )
    print()
    print("  完整链接（含令牌，请勿截图外发）：")
    print(f"  {url}")
    print()

    if not print_only and _alive(base):
        with contextlib.suppress(Exception):  # 没有图形环境时就只打印
            webbrowser.open(url)
    return 0
