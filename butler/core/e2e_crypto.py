# -*- coding: utf-8 -*-
"""应用层端到端加密 (E2E) — REST API 与 Runner WebSocket 共用。

设计目标
--------
TLS/WSS 只能保护链路；反向代理、日志、抓包调试或本地落盘仍可能看到
明文 JSON。本模块在业务载荷外再包一层 AES-256-GCM 信封，密钥由双方
共享的 Bearer/runner token 派生，第三方即使持有密文也无法解出业务内容。

协议
----
    {
      "v": 1,
      "alg": "AES-256-GCM",
      "kid": "<token 指纹前 16 位>",
      "ts": 1730000000,
      "nonce": "<base64 12B>",
      "ct": "<base64 密文+tag>"
    }

- 密钥：HKDF-SHA256(token, salt=随机 16B, info=context)，每条消息独立 salt；
- AAD：``butler-e2e|v1|<context>|<ts>|<kid>``，绑定上下文和时间戳；
- ``ts`` 超出 TTL 或来自未来超过 60s 即拒绝，降低重放窗口；
- ``context`` 区分 ``rest`` / ``runner``，两域密钥不可互用。

注意：这是客户端 ↔ Butler 进程之间的应用层加密；Butler 进程本身需要
解密后执行业务，因此不等同于"服务端也看不到明文"的严格 E2E。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from typing import Any, Dict, Optional

try:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
except ImportError as exc:  # pragma: no cover - 依赖缺失时给出明确提示
    raise ImportError(
        "端到端加密需要 cryptography 依赖；请执行 pip install cryptography"
    ) from exc


ENVELOPE_VERSION = 1
ALGORITHM = "AES-256-GCM"
DEFAULT_TTL_SECONDS = 300
_FUTURE_SKEW_SECONDS = 60
_SALT_BYTES = 16
_NONCE_BYTES = 12


class E2EError(ValueError):
    """端到端加密信封无效、过期或密钥不匹配。"""


def token_fingerprint(secret: str) -> str:
    """返回 token 的短指纹，用于定位密钥版本（不可逆）。"""
    return hashlib.sha256(str(secret).encode("utf-8")).hexdigest()[:16]


def derive_key(secret: str, context: str, salt: bytes) -> bytes:
    """从共享 secret 派生 256 位 AES-GCM 密钥。"""
    if not secret:
        raise E2EError("E2E secret 不能为空")
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        info=f"butler-e2e|v1|{context}".encode("utf-8"),
    ).derive(str(secret).encode("utf-8"))


def _aad(context: str, timestamp: int, kid: str) -> bytes:
    return f"butler-e2e|v{ENVELOPE_VERSION}|{context}|{timestamp}|{kid}".encode("utf-8")


def is_envelope(data: Any) -> bool:
    """判断对象是否像一个 E2E 信封。"""
    return (
        isinstance(data, dict)
        and data.get("v") == ENVELOPE_VERSION
        and data.get("alg") == ALGORITHM
        and {"ts", "nonce", "ct"} <= set(data)
    )


def encrypt_payload(payload: Any, secret: str, context: str = "rest",
                    ttl: Optional[int] = None) -> Dict[str, Any]:
    """加密任意 JSON 可序列化载荷，返回 E2E 信封。"""
    timestamp = int(time.time())
    kid = token_fingerprint(secret)
    salt = os.urandom(_SALT_BYTES)
    nonce = os.urandom(_NONCE_BYTES)
    key = derive_key(secret, context, salt)
    plaintext = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, _aad(context, timestamp, kid))
    envelope = {
        "v": ENVELOPE_VERSION,
        "alg": ALGORITHM,
        "kid": kid,
        "ts": timestamp,
        "salt": base64.b64encode(salt).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ct": base64.b64encode(ciphertext).decode("ascii"),
    }
    if ttl is not None:
        envelope["ttl"] = int(ttl)
    return envelope


def decrypt_payload(envelope: Dict[str, Any], secret: str, context: str = "rest",
                    ttl: int = DEFAULT_TTL_SECONDS,
                    now: Optional[int] = None) -> Any:
    """验证并解密 E2E 信封，返回原始 JSON 载荷。"""
    if not is_envelope(envelope):
        raise E2EError("不是有效的 E2E 信封")
    if not secret:
        raise E2EError("E2E secret 不能为空")

    kid = str(envelope.get("kid") or "")
    if kid != token_fingerprint(secret):
        raise E2EError("E2E 密钥不匹配")

    try:
        timestamp = int(envelope["ts"])
    except (TypeError, ValueError) as exc:
        raise E2EError("E2E 时间戳无效") from exc

    current = int(time.time()) if now is None else int(now)
    if timestamp - current > _FUTURE_SKEW_SECONDS:
        raise E2EError("E2E 时间戳来自未来")
    if current - timestamp > max(1, int(ttl)):
        raise E2EError("E2E 信封已过期")

    try:
        salt = base64.b64decode(envelope.get("salt", "")) if envelope.get("salt") else b""
        nonce = base64.b64decode(envelope["nonce"])
        ciphertext = base64.b64decode(envelope["ct"])
    except Exception as exc:
        raise E2EError("E2E 信封编码无效") from exc

    # 兼容旧信封：没有 salt 时用固定 salt 派生（仅用于过渡，不建议）。
    salt = salt or b"butler-e2e-v1"
    key = derive_key(secret, context, salt)
    try:
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, _aad(context, timestamp, kid))
        return json.loads(plaintext.decode("utf-8"))
    except E2EError:
        raise
    except Exception as exc:
        raise E2EError("E2E 解密失败（密钥或密文不匹配）") from exc


def envelope_key_id(secret: str) -> str:
    """供客户端显示当前密钥版本。"""
    return token_fingerprint(secret)
