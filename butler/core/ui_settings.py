"""面板里的「设置」——目前只管一件事：让用户不必回终端就能把模型接上。

为什么值得单独一个模块：
    首页再怎么打磨，没配 key 的产品等于一块黑板。而原来唯一的路径是
    「打开终端 → butler config → 交互问答 → 重启 → 回来刷新」。
    这里把同一套写入（``.env`` + ``PROVIDER_DEFAULTS``）搬到页面上，
    写入方式与 ``butler config`` 完全一致，不另造密钥源。

安全边界（有意为之）：
    - 只接受 ``PROVIDER_DEFAULTS`` 里的 provider，key 只写进仓库根的 ``.env``（0600）。
    - 接口从不回显完整 key，只回「已配置 / 提示前 4 位」。
    - 写完后同步到当前进程的 ``os.environ``，不用重启网关就能用。
"""

from __future__ import annotations

import contextlib
import logging
import os
from pathlib import Path
from typing import Any

logger = logging.getLogger("UISettings")

_ENV_OVERRIDE = "BUTLER_ENV_FILE"


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def env_path() -> Path:
    override = os.getenv(_ENV_OVERRIDE)
    return Path(override) if override else repo_root() / ".env"


def config_get(key: str, default: Any = None) -> Any:
    try:
        from package.core_utils.config_loader import config_loader

        value = config_loader.get(key)
        return default if value is None else value
    except Exception:  # noqa: BLE001
        return default


def _providers() -> dict[str, dict[str, Any]]:
    try:
        from butler.core.config_model import PROVIDER_DEFAULTS

        return dict(PROVIDER_DEFAULTS)
    except Exception:  # noqa: BLE001 - 配置模型改名时退化成只有一个 deepseek
        return {
            "deepseek": {
                "base_url": "https://api.deepseek.com/v1",
                "model_name": "deepseek-chat",
                "key_env": "DEEPSEEK_API_KEY",
                "display_name": "DeepSeek",
            }
        }


def _masked(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    if len(value) <= 8:
        return "***"
    return f"{value[:4]}***{value[-4:]}"


def _read_env_file() -> dict[str, str]:
    path = env_path()
    if not path.exists():
        return {}
    try:
        from dotenv import dotenv_values

        return {k: (v or "") for k, v in dotenv_values(path).items()}
    except Exception:  # noqa: BLE001
        values: dict[str, str] = {}
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                if "=" in line and not line.strip().startswith("#"):
                    key, _, value = line.partition("=")
                    values[key.strip()] = value.strip().strip('"').strip("'")
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).debug("exception ignored", exc_info=True)
        return values


def llm_status() -> dict[str, Any]:
    """当前接的是哪家、有没有 key、从哪读到的；顺带给出可选项。"""
    providers = _providers()
    file_values = _read_env_file()

    provider = (
        os.getenv("AI_PROVIDER")
        or file_values.get("AI_PROVIDER")
        or str(config_get("agent.provider", "") or "")
        or "deepseek"
    )
    defaults = providers.get(provider) or providers.get("deepseek") or {}
    key_env = str(defaults.get("key_env") or "DEEPSEEK_API_KEY")

    configured_names: list[str] = []
    for spec in providers.values():
        name = str(spec.get("key_env") or "")
        if name and (os.getenv(name) or file_values.get(name)):
            configured_names.append(name)

    env_value = os.getenv(key_env) or file_values.get(key_env) or ""
    api_cfg = config_get("api", {}) or {}
    if isinstance(api_cfg, dict):
        for name, value in api_cfg.items():
            if (
                str(name).endswith("_key")
                and str(value or "").strip()
                and name not in configured_names
            ):
                configured_names.append(str(name))

    return {
        "provider": provider,
        "provider_label": str(defaults.get("display_name") or provider),
        "key_env": key_env,
        "key_hint": _masked(env_value),
        "configured": bool(configured_names),
        "sources": sorted(set(configured_names))[:8],
        "model": str(
            os.getenv("MODEL_NAME")
            or file_values.get("MODEL_NAME")
            or config_get("agent.model", "")
            or ""
        ),
        "base_url": str(defaults.get("base_url") or ""),
        "env_file": str(env_path()),
        "env_exists": env_path().exists(),
        "providers": [
            {
                "id": key,
                "label": str(spec.get("display_name") or key),
                "key_env": str(spec.get("key_env") or ""),
                "model": str(spec.get("model_name") or ""),
                "configured": bool(
                    os.getenv(str(spec.get("key_env") or ""))
                    or file_values.get(str(spec.get("key_env") or ""))
                ),
            }
            for key, spec in providers.items()
        ],
    }


def save_llm(payload: dict[str, Any]) -> dict[str, Any]:
    """把 provider / key /（可选）model 写进 .env，并立即生效。"""
    providers = _providers()
    provider = str(payload.get("provider") or "").strip()
    api_key = str(payload.get("key") or "").strip()
    model = str(payload.get("model") or "").strip()

    if provider not in providers:
        return {
            "success": False,
            "code": "bad_provider",
            "error": f"不认识的 provider：{provider or '(空)'}",
            "allowed": sorted(providers),
        }
    if not api_key:
        return {"success": False, "code": "empty_key", "error": "Key 不能为空"}
    if len(api_key) < 8:
        return {
            "success": False,
            "code": "short_key",
            "error": "Key 看起来太短了，检查一下是不是复制少了",
        }

    defaults = providers[provider]
    key_env = str(defaults.get("key_env") or "DEEPSEEK_API_KEY")
    path = env_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.touch()
        from dotenv import set_key

        set_key(str(path), "AI_PROVIDER", provider)
        set_key(str(path), key_env, api_key)
        if model:
            set_key(str(path), "MODEL_NAME", model)
        if defaults.get("base_url"):
            set_key(str(path), "API_BASE_URL", str(defaults["base_url"]))
        with contextlib.suppress(OSError):
            path.chmod(0o600)
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "code": "write_failed", "error": f"写入 .env 失败：{exc}"}

    os.environ["AI_PROVIDER"] = provider
    os.environ[key_env] = api_key
    if model:
        os.environ["MODEL_NAME"] = model

    logger.info("已通过面板配置模型：%s（%s）", provider, key_env)
    return {"success": True, "saved": True, "status": llm_status()}


def clear_llm(payload: dict[str, Any]) -> dict[str, Any]:
    """清掉某家的 key（默认当前 provider）。只影响 .env 与当前进程。"""
    status = llm_status()
    provider = str(payload.get("provider") or status.get("provider") or "")
    providers = _providers()
    spec = providers.get(provider)
    if spec is None:
        return {"success": False, "code": "bad_provider", "error": f"不认识的 provider：{provider}"}
    key_env = str(spec.get("key_env") or "")
    try:
        from dotenv import set_key

        path = env_path()
        if path.exists():
            set_key(str(path), key_env, "")
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "code": "write_failed", "error": f"写入 .env 失败：{exc}"}
    os.environ.pop(key_env, None)
    return {"success": True, "cleared": key_env, "status": llm_status()}


def checklist() -> list[dict[str, Any]]:
    """上手清单：每一条都是「现在就能做」的动作，做完自动打勾。"""
    llm = llm_status()
    confirm_enabled = bool(config_get("ui.confirm_enabled", True))
    max_cost = float(config_get("agent.max_cost", 0) or 0)
    max_tokens = int(config_get("agent.max_tokens", 0) or 0)

    ran_something = False
    try:
        from butler.core import usage_ledger

        ran_something = bool((usage_ledger.summary(days=30) or {}).get("calls"))
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).debug("exception ignored", exc_info=True)
    if not ran_something:
        try:
            from butler.core.agent_runtime.checkpoints import get_checkpoint_store

            ran_something = bool(get_checkpoint_store().turns(limit=1))
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).debug("exception ignored", exc_info=True)

    scheduled = False
    try:
        from butler.core.cron import get_store

        scheduled = bool(get_store().list_tasks())
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).debug("exception ignored", exc_info=True)

    return [
        {
            "id": "llm",
            "title": "接一个模型",
            "done": bool(llm.get("configured")),
            "detail": (
                f"已用 {llm.get('key_env')}（{llm.get('key_hint') or '已配置'}）"
                if llm.get("configured")
                else "没有 key 就发不出任务。填一次，存在本机 .env 里，不上传。"
            ),
            "action": "fill_llm",
        },
        {
            "id": "confirm",
            "title": "让它动手前先问你",
            "done": confirm_enabled,
            "detail": "改文件、执行命令、花钱这类动作入队等你点头；无人值守时超时按拒绝。",
            "action": "open_activity",
        },
        {
            "id": "budget",
            "title": "设一个花费上限",
            "done": max_cost > 0 or max_tokens > 0,
            "detail": (
                f"单任务上限：{max_cost or '—'} 元 / {max_tokens or '—'} tokens"
                if max_cost > 0 or max_tokens > 0
                else "在 config/config.yaml 设 agent.max_cost，跑飞的循环会自己停。"
            ),
            "action": "show_budget",
        },
        {
            "id": "first",
            "title": "让它替你办一件事",
            "done": ran_something,
            "detail": "从今日页的示例卡点一条，先说清楚要什么，再让它动。",
            "action": "open_chat",
        },
        {
            "id": "schedule",
            "title": "交代一件到点要做的事",
            "done": scheduled,
            "detail": "比如每天早上把下载文件夹理一遍；到点自己跑，做完留证据。",
            "action": "open_schedule",
        },
    ]
