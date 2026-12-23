"""ConfigManager 兼容门面与 ConfigLoader 同源、同优先级回归测试。"""

from butler.core.config_manager import ConfigManager
from package.core_utils.config_loader import config_loader


def test_manager_and_loader_read_the_same_value():
    manager = ConfigManager()
    assert manager.get("api.provider") == config_loader.get("api.provider")
    assert manager.get("display.theme") == config_loader.get("display.theme")
    assert manager.get("api.deepseek.key") == config_loader.get("api.deepseek_key")
    assert manager.get("api.deepseek.key") == config_loader.get("api.deepseek.key")


def test_manager_set_is_visible_to_loader_immediately(monkeypatch):
    manager = ConfigManager()
    original = config_loader.get("display.theme")
    try:
        assert manager.set("display.theme", "dark", persist=False) is True
        assert config_loader.get("display.theme") == "dark"
    finally:
        manager.set("display.theme", original, persist=False)


def test_manager_get_all_is_a_snapshot():
    manager = ConfigManager()
    snapshot = manager.get_all()
    assert isinstance(snapshot, dict) and "api" in snapshot
    snapshot["api"]["provider"] = "mutated"
    assert manager.get("api.provider") != "mutated"
