"""兼容层：历史 `config.config` 导入统一转发到唯一的配置加载器。

请新代码使用 `from package.core_utils.config_loader import config_loader`。
"""

from package.core_utils.config_loader import ConfigLoader, config_loader

__all__ = ["ConfigLoader", "config_loader"]
