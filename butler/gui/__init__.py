"""Butler GUI 模块"""

import os


def show_config_wizard_if_needed():
    """检查是否需要显示配置向导（V2版）"""
    from butler.core.config_manager import config_manager
    from butler.gui.config_wizard_enhanced_v2 import ConfigWizardV2

    # 检查是否已配置了必需的 API 密钥
    deepseek_key = config_manager.get("api.deepseek_key") or os.getenv("DEEPSEEK_API_KEY", "")

    if not deepseek_key or "YOUR_" in str(deepseek_key):
        print("检测到缺少 API 密钥，显示配置向导 V2")
        wizard = ConfigWizardV2()
        wizard.root.mainloop()
        return True

    return False


def __getattr__(name):
    """延迟导入依赖 tkinter 的窗口类，避免无显示环境下 import butler.gui 失败。"""
    if name == "EnhancedConfigWizard":
        from butler.gui.config_wizard_enhanced import EnhancedConfigWizard

        return EnhancedConfigWizard
    if name == "ConfigWizardV2":
        from butler.gui.config_wizard_enhanced_v2 import ConfigWizardV2

        return ConfigWizardV2
    if name == "StartupWizard":
        from butler.gui.startup_wizard import StartupWizard

        return StartupWizard
    if name == "show_startup_wizard_if_needed":
        from butler.gui.startup_wizard import show_startup_wizard_if_needed

        return show_startup_wizard_if_needed
    raise AttributeError(name)


__all__ = [
    "EnhancedConfigWizard",
    "ConfigWizardV2",
    "show_config_wizard_if_needed",
    "StartupWizard",
    "show_startup_wizard_if_needed",
]
