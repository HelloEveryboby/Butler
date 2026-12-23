"""已废弃的兼容入口：统一转发到 :mod:`butler.butler_app`。

历史上这里曾是一份独立的增强启动器；设置向导、配置校验、TUI/Web 回退
现已合并到 ``butler.butler_app.main``，请勿在本文件新增启动逻辑。
"""

from __future__ import annotations

from butler.butler_app import Butler, CommandPanel, USBScreen, main

__all__ = ["Butler", "CommandPanel", "USBScreen", "initialize_butler_environment", "main"]


def initialize_butler_environment() -> None:
    """兼容旧调用：执行首次运行向导并校验必需配置。"""
    from butler.core.config_manager import config_manager
    from butler.gui.config_wizard_enhanced import show_config_wizard_if_needed
    from butler.gui.startup_wizard import show_startup_wizard_if_needed

    show_startup_wizard_if_needed()
    is_valid, missing_keys = config_manager.validate_required_keys()
    if not is_valid and show_config_wizard_if_needed():
        config_manager.reload()
