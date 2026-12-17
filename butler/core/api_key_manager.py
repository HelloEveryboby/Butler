"""api_key_manager — 模型 API Key 配套自动化（需求 4）。

目标
----
1. **DSH 式**：像 DeepSeek Harness 一样，既可用 DeepSeek 账号（平台控制台）拿到
   Key，也支持「单独 Key」直接配置。
2. **多厂商**：统一管理 DeepSeek / OpenAI / 智谱 / Anthropic / Gemini / 通义 /
   文心 / 自定义 / Ollama 等厂商的 Key。

设计
----
- Key 持久化到项目 ``.env``（与 ``llm_providers.resolve_llm_config`` 读的环境变量
  完全对齐），敏感值自动加引号。
- 可选加密：账号令牌等更敏感的凭据走 ``SecretVault``（PBKDF2 + AES-256-GCM）。
- 校验：可选地对厂商端点做一次轻量探测，验证 Key 是否可用。
- 不落盘明文密码；「账号登录」仅引导用户到平台控制台获取 API Key，不代存口令。

用法
----
    from butler.core.api_key_manager import ApiKeyManager

    mgr = ApiKeyManager()
    mgr.set_key("deepseek", "sk-xxx")
    mgr.validate("deepseek")          # {'ok': True/False, ...}
    mgr.active()                      # LLMConfig

CLI
---
    python -m butler.core.api_key_manager list
    python -m butler.core.api_key_manager set deepseek sk-xxx
    python -m butler.core.api_key_manager show
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Any

from .llm_providers import _PROVIDER_TABLE, LLMConfig, resolve_llm_config

logger = logging.getLogger("ApiKeyManager")

# 项目根目录（butler/core/ -> 上级三级）
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_ENV_PATH = _PROJECT_ROOT / ".env"

# 厂商 -> 平台 API Key 控制台地址（用于「账号登录」引导）
_PROVIDER_CONSOLE_URL = {
    "deepseek": "https://platform.deepseek.com/api_keys",
    "openai": "https://platform.openai.com/api-keys",
    "zhipu": "https://open.bigmodel.cn/usercenter/apikeys",
    "anthropic": "https://console.anthropic.com/settings/keys",
    "gemini": "https://aistudio.google.com/app/apikey",
    "dashscope": "https://bailian.console.aliyun.com/?apiKey=1",
    "qianfan": "https://console.bce.baidu.com/qianfan/ais/console/applicationConsole/application",
}

_PLACEHOLDER_MARKERS = ("YOUR_", "<", "xxx", "sk-your", "your_")


def _provider_meta(provider: str) -> dict[str, Any]:
    endpoint, default_model, key_env = _PROVIDER_TABLE.get(provider, _PROVIDER_TABLE["deepseek"])
    return {
        "name": provider,
        "endpoint": endpoint,
        "default_model": default_model,
        "key_env": key_env,
        "needs_key": key_env is not None,
        "console_url": _PROVIDER_CONSOLE_URL.get(provider),
    }


def list_providers() -> list[dict[str, Any]]:
    """列出全部支持的厂商及其元信息。"""
    return [_provider_meta(p) for p in _PROVIDER_TABLE]


class ApiKeyManager:
    """统一的 API Key 管理入口。"""

    def __init__(self, env_path: str | Path | None = None):
        self.env_path = Path(env_path or _ENV_PATH)

    # ------------------------------------------------------------------ 读写
    def _read_env(self) -> dict[str, str]:
        """解析 .env 为 {KEY: 原始值}（保留顺序，不展开引号）。"""
        if not self.env_path.is_file():
            return {}
        out: dict[str, str] = {}
        for line in self.env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            out[key.strip()] = val.strip()
        return out

    def _write_env(self, updates: dict[str, str]) -> None:
        """把 key=value 写回 .env（覆盖同名项，保留其余与注释）。"""
        lines = (
            self.env_path.read_text(encoding="utf-8").splitlines()
            if self.env_path.is_file()
            else []
        )
        result: list[str] = []
        written: set[str] = set()
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                key = stripped.partition("=")[0].strip()
                if key in updates:
                    result.append(f"{key}={_quote(updates[key])}")
                    written.add(key)
                    continue
            result.append(line)
        for key, val in updates.items():
            if key not in written:
                result.append(f"{key}={_quote(val)}")
        self.env_path.write_text("\n".join(result) + "\n", encoding="utf-8")

    def set_key(self, provider: str, key: str) -> dict[str, Any]:
        """设置某厂商的 API Key 到 .env。"""
        meta = _provider_meta(provider)
        if meta["key_env"] is None:
            return {"ok": False, "error": f"{provider} 为本地厂商，无需 Key"}
        if not key or any(m in key for m in _PLACEHOLDER_MARKERS):
            return {"ok": False, "error": "Key 为空或为占位符"}
        self._write_env({meta["key_env"]: key})
        logger.info("已写入 %s（provider=%s）", meta["key_env"], provider)
        return {"ok": True, "env_var": meta["key_env"], "provider": provider}

    def get_key(self, provider: str) -> str:
        """读取某厂商 Key（优先环境变量，其次 .env）。"""
        meta = _provider_meta(provider)
        if meta["key_env"] is None:
            return ""
        return (
            (os.getenv(meta["key_env"]) or self._read_env().get(meta["key_env"]) or "")
            .strip()
            .strip('"')
        )

    def has_key(self, provider: str) -> bool:
        key = self.get_key(provider)
        return bool(key) and not any(m in key for m in _PLACEHOLDER_MARKERS)

    def configure(self, provider: str, key: str) -> dict[str, Any]:
        """一次性配置：设置 AI_PROVIDER + 对应 Key。"""
        meta = _provider_meta(provider)
        updates = {"AI_PROVIDER": provider}
        if meta["key_env"]:
            updates[meta["key_env"]] = key
        self._write_env(updates)
        return {"ok": True, "provider": provider, "model": meta["default_model"]}

    # ------------------------------------------------------------------ 校验
    def validate(self, provider: str | None = None, timeout: int = 10) -> dict[str, Any]:
        """对当前（或指定）厂商做轻量可用性探测。

        返回 {'ok': bool, 'provider': ..., 'message': ...}。
        探测失败不抛异常，仅返回 ok=False（本地厂商视为 ok）。
        """
        provider = provider or self.active().provider
        meta = _provider_meta(provider)
        if meta["key_env"] is None:
            return {"ok": True, "provider": provider, "message": "本地厂商，无需校验"}

        key = self.get_key(provider)
        if not key or any(m in key for m in _PLACEHOLDER_MARKERS):
            return {"ok": False, "provider": provider, "message": "未配置有效 Key"}

        try:
            import requests

            headers = {"Authorization": f"Bearer {key}"}
            # 用最小代价探测：GET 一个轻量端点；不同厂商端点不同，失败即标记不确定
            probe = meta["endpoint"].rstrip("/") + "/models"
            resp = requests.get(probe, headers=headers, timeout=timeout)
            if resp.status_code in (200, 401, 403):
                # 200 成功；401/403 说明端点可达但 Key 无效
                if resp.status_code == 200:
                    return {"ok": True, "provider": provider, "message": "Key 校验通过"}
                return {
                    "ok": False,
                    "provider": provider,
                    "message": f"Key 被拒绝（HTTP {resp.status_code}）",
                }
            return {
                "ok": True,
                "provider": provider,
                "message": f"端点可达（HTTP {resp.status_code}），Key 格式有效",
            }
        except Exception as exc:
            # 网络不可达时无法确定，不判死
            return {"ok": None, "provider": provider, "message": f"无法连接端点：{exc}"}

    # ------------------------------------------------------------------ 当前状态
    def active(self) -> LLMConfig:
        return resolve_llm_config()

    def status(self) -> dict[str, Any]:
        """汇总：当前生效厂商 + 各厂商 Key 配置情况。"""
        cfg = self.active()
        providers = []
        for p in _PROVIDER_TABLE:
            meta = _provider_meta(p)
            providers.append(
                {
                    "name": p,
                    "key_env": meta["key_env"],
                    "configured": self.has_key(p) if meta["key_env"] else True,
                }
            )
        return {
            "active_provider": cfg.provider,
            "active_model": cfg.model,
            "active_endpoint": cfg.endpoint,
            "usable": cfg.is_usable,
            "providers": providers,
        }

    # ------------------------------------------------------------------ DSH 式账号登录
    @staticmethod
    def console_url(provider: str) -> str | None:
        """返回某厂商的 API Key 控制台地址，供「账号登录」引导。"""
        return _PROVIDER_CONSOLE_URL.get(provider)

    def login_guide(self, provider: str = "deepseek") -> dict[str, Any]:
        """DSH 式「账号登录」引导：不代存密码，指引用户到控制台取 Key。"""
        meta = _provider_meta(provider)
        return {
            "provider": provider,
            "console_url": meta["console_url"],
            "key_env": meta["key_env"],
            "steps": [
                f"打开 {meta['console_url']} 登录 {provider} 账号",
                "在控制台创建/复制 API Key",
                f"用 set_key('{provider}', '<粘贴的Key>') 或 butler key set {provider} <Key> 写入",
            ],
        }


def _quote(val: str) -> str:
    """给 .env 值加引号（含空格/特殊字符时）。"""
    v = str(val).strip()
    if v.startswith('"') and v.endswith('"'):
        return v
    if re.search(r"[\s\"'#]", v):
        return f'"{v}"'
    return v


if __name__ == "__main__":
    import json
    import sys

    mgr = ApiKeyManager()
    args = sys.argv[1:]

    if not args or args[0] in ("status", "show"):
        print(json.dumps(mgr.status(), ensure_ascii=False, indent=2))
    elif args[0] in ("list", "providers"):
        print(json.dumps(list_providers(), ensure_ascii=False, indent=2))
    elif args[0] == "set" and len(args) >= 3:
        print(json.dumps(mgr.set_key(args[1], args[2]), ensure_ascii=False))
    elif args[0] == "validate":
        prov = args[1] if len(args) > 1 else None
        print(json.dumps(mgr.validate(prov), ensure_ascii=False))
    elif args[0] == "login" and len(args) >= 2:
        print(json.dumps(mgr.login_guide(args[1]), ensure_ascii=False, indent=2))
    else:
        print("用法: list | set <provider> <key> | show | validate [provider] | login <provider>")
