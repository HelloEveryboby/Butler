"""网关访问令牌的统一来源。

面板要能跑起来，前提是「浏览器拿着一个令牌」；令牌不能写在前端里，也不能要求用户
自己去 vault 里翻。所以这里把它收敛成一处：

    SecretVault(rest_api_bearer_token)  →  环境变量 BUTLER_API_TOKEN  →  data/api_token(0600)

``butler open`` 会确保令牌存在，然后把带令牌的地址打印出来（放在 URL 片段里，
不会进服务端日志）。服务端只读不生成；真没有时返回一句能照做的提示。
"""

from __future__ import annotations

import contextlib
import logging
import os
import secrets
from pathlib import Path

from butler.core.constants import DATA_DIR

logger = logging.getLogger("APIToken")

TOKEN_FILE = DATA_DIR / "api_token"
_KEY = "rest_api_bearer_token"


def _from_file() -> str | None:
    try:
        if not TOKEN_FILE.exists():
            return None
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if not token:
            return None
        mode = TOKEN_FILE.stat().st_mode & 0o777
        if mode & 0o077:
            logger.warning("令牌文件权限过宽（%o），建议 chmod 600 %s", mode, TOKEN_FILE)
        return token
    except Exception as exc:  # noqa: BLE001
        logger.warning("读取令牌文件失败: %s", exc)
        return None


def _from_vault() -> str | None:
    try:
        from butler.core.secret_vault import secret_vault

        return secret_vault.get_secret(_KEY) or None
    except Exception:  # noqa: BLE001 - 保险库没解锁时退回其它来源
        return None


def read_api_token() -> str | None:
    """只读：环境变量 → vault → 文件。环境变量显式覆盖，方便临时换机调试。"""
    return (os.getenv("BUTLER_API_TOKEN") or "").strip() or _from_vault() or _from_file()


def write_api_token(token: str) -> Path:
    """把令牌落到 data/api_token，权限 0600。"""
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(token, encoding="utf-8")
    with contextlib.suppress(OSError):  # Windows 上可能不支持 chmod
        TOKEN_FILE.chmod(0o600)
    return TOKEN_FILE


def ensure_api_token(refresh: bool = False) -> str:
    """保证有一个可用令牌；没有就生成一个。``butler open`` 用它。"""
    if not refresh:
        existing = read_api_token()
        if existing:
            return existing

    token = secrets.token_urlsafe(32)
    try:
        write_api_token(token)
    except Exception as exc:  # noqa: BLE001
        logger.warning("写入令牌文件失败: %s", exc)
    try:
        from butler.core.secret_vault import secret_vault

        secret_vault.set_secret(_KEY, token)
    except Exception:  # noqa: BLE001 - vault 未初始化就算了，文件已经够用
        logging.getLogger(__name__).debug("exception ignored", exc_info=True)
    return token
