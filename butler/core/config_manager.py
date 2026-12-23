"""兼容层：历史 ConfigManager 统一委托给唯一的 ConfigLoader。

新代码请直接使用 ``package.core_utils.config_loader.config_loader``。
保留本模块是为了不破坏 GUI 向导等旧调用方，但不再维护第二份配置缓存，
避免 YAML / .env 优先级相反、热更新看不到等问题。
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Dict

from dotenv import load_dotenv, set_key

from butler.core.config_model import PROVIDER_KEY_PATHS, SECRET_CONFIG_ENV
from package.core_utils.config_loader import config_loader

logger = logging.getLogger(__name__)


class ConfigManager:
    """统一配置管理兼容门面（单例）。"""

    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self.project_root = Path(__file__).resolve().parent.parent.parent
        self.env_file = self.project_root / ".env"
        self.config_dir = self.project_root / "config"
        self.config_yaml = self.config_dir / "config.yaml"
        self.config_json = self.config_dir / "system_config.json"
        load_dotenv(self.env_file)
        self._initialized = True

    def _loader(self):
        return config_loader

    def get(self, key_path: str, default: Any = None) -> Any:
        """读取配置（与 config_loader 完全一致，支持旧键别名和环境变量回退）。"""
        return self._loader().get(key_path, default)

    def set(self, key_path: str, value: Any, persist: bool = True) -> bool:
        """写入配置：密钥落 .env，其余写 config.yaml，并立即生效。"""
        try:
            if not persist:
                return self._loader().set(key_path, value, persist=False)

            # 密钥不能以明文写进 config.yaml；沿用 .env 并同步到进程环境。
            from butler.core.config_model import LEGACY_CONFIG_ALIASES

            resolved = LEGACY_CONFIG_ALIASES.get(key_path, key_path)
            env_name = SECRET_CONFIG_ENV.get(resolved)
            if env_name:
                import os

                if not self.env_file.exists():
                    self.env_file.touch()
                set_key(self.env_file, env_name, str(value))
                os.environ[env_name] = str(value)
                # 重新加载 YAML 占位符，使配置对象立即看到新密钥。
                self._loader()._load()
                return True

            return self._loader().set(key_path, value)
        except Exception as e:
            logger.error(f"设置配置失败: {key_path}, 错误: {e}")
            return False

    def reload(self):
        """重新加载配置（所有读取方共享同一对象，立即生效）。"""
        self._loader()._load()

    def get_all(self) -> Dict[str, Any]:
        return self._loader()._config.copy()

    def validate_required_keys(self) -> tuple[bool, list]:
        """验证当前 provider 所需的 API 密钥是否已配置。"""
        provider = self.get("api.provider", "deepseek") or "deepseek"
        cfg_path, env_name, _field = PROVIDER_KEY_PATHS.get(
            provider, PROVIDER_KEY_PATHS["deepseek"]
        )
        key_val = self.get(cfg_path) or self.get(env_name.lower(), "")
        if not key_val or "YOUR_" in str(key_val):
            return False, [env_name]
        return True, []


# 全局实例
config_manager = ConfigManager()
