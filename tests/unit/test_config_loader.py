"""配置加载器回归测试：密钥不落盘、完整 schema、旧键兼容。"""

from pathlib import Path

import yaml

from package.core_utils import config_loader as loader_module


def _load(tmp_path: Path, monkeypatch, text: str):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(text, encoding="utf-8")
    monkeypatch.setattr(loader_module, "SYSTEM_CONFIG_YAML", cfg)
    monkeypatch.setattr(loader_module, "SYSTEM_CONFIG_JSON", tmp_path / "system_config.json")
    loader = loader_module.ConfigLoader.__new__(loader_module.ConfigLoader)
    loader._load()
    return loader, cfg


def test_secret_placeholder_is_not_written_as_plaintext(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-super-secret-12345")
    loader, cfg = _load(
        tmp_path,
        monkeypatch,
        'api:\n  provider: deepseek\n  deepseek_key: "${DEEPSEEK_API_KEY:-}"\n'
        'runner_server:\n  token: "${BUTLER_RUNNER_TOKEN:-}"\n',
    )
    assert loader.get("api.deepseek_key") == "sk-super-secret-12345"
    assert loader.save({"voice": {"mode": "text"}}) is True
    saved_text = cfg.read_text(encoding="utf-8")
    assert "sk-super-secret-12345" not in saved_text
    assert "${DEEPSEEK_API_KEY:-}" in saved_text
    assert "${BUTLER_RUNNER_TOKEN:-}" in saved_text


def test_dream_update_source_and_agent_sections_are_loaded(tmp_path, monkeypatch):
    loader, _ = _load(
        tmp_path,
        monkeypatch,
        'agent:\n  topic_windows: false\n  enable_planning: true\n'
        'persona:\n  speaking_style: calm\n'
        'dream:\n  enabled: false\n  beta: 0.9\n  betas: [0.5, 0.9]\n'
        'update_source:\n  assets_base_url: "https://example.invalid/assets/"\n',
    )
    assert loader.get("dream.enabled") is False
    assert loader.get("dream.beta") == 0.9
    assert loader.get("update_source.assets_base_url") == "https://example.invalid/assets/"
    assert loader.get("agent.topic_windows") is False
    assert loader.get("agent.enable_planning") is True
    assert loader.get("persona.speaking_style") == "calm"

    from butler.core.dream.butler_adapter import load_settings

    settings = load_settings(loader)
    assert settings["enabled"] is False
    assert settings["beta"] == 0.9
    assert settings["betas"] == [0.5, 0.9]


def test_legacy_nested_key_paths_resolve_to_current_fields(tmp_path, monkeypatch):
    loader, _ = _load(
        tmp_path,
        monkeypatch,
        'api:\n  provider: deepseek\n  base_url: "https://api.example/v1"\n'
        '  model_name: custom-model\n  deepseek_key: sk-abc\n'
        '  baidu_app_id: app-1\n  baidu_api_key: bd-key\n',
    )
    assert loader.get("api.deepseek.key") == "sk-abc"
    assert loader.get("api.deepseek.endpoint") == "https://api.example/v1"
    assert loader.get("api.deepseek.model") == "custom-model"
    assert loader.get("api.baidu.app_id") == "app-1"
    assert loader.get("api.baidu.api_key") == "bd-key"


def test_set_persists_dotted_path_and_reloads(tmp_path, monkeypatch):
    loader, cfg = _load(tmp_path, monkeypatch, 'display:\n  theme: google\n')
    assert loader.set("display.theme", "dark") is True
    assert yaml.safe_load(cfg.read_text(encoding="utf-8"))["display"]["theme"] == "dark"
    fresh = loader_module.ConfigLoader.__new__(loader_module.ConfigLoader)
    fresh._load()
    assert fresh.get("display.theme") == "dark"


def test_config_config_is_compatibility_shim():
    from config.config import ConfigLoader as ShimLoader
    from config.config import config_loader as shim_loader

    assert ShimLoader is loader_module.ConfigLoader
    assert shim_loader is loader_module.config_loader
