"""多浏览器打包脚本测试：Chrome / Firefox / Safari 的 manifest 与 zip 内容。"""

from __future__ import annotations

import importlib.util
import json
import zipfile
from pathlib import Path

EXT_DIR = Path(__file__).resolve().parents[2] / "frontend" / "translate"


def _load_packager():
    script = EXT_DIR / "scripts" / "package_browsers.py"
    spec = importlib.util.spec_from_file_location("butler_package_browsers", script)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_package_browsers_builds_three_flavors(tmp_path):
    packager = _load_packager()
    outputs = packager.package_browsers(EXT_DIR, tmp_path)
    assert set(outputs) == {"chrome", "firefox", "safari"}
    version = json.loads((EXT_DIR / "manifest.json").read_text(encoding="utf-8"))["version"]
    for browser in ("chrome", "firefox", "safari"):
        zip_path = tmp_path / f"butler-translate-{version}-{browser}.zip"
        assert zip_path.exists() and zip_path.stat().st_size > 100_000
        with zipfile.ZipFile(zip_path) as zf:
            names = set(zf.namelist())
            assert "manifest.json" in names
            assert "dist/background.js" in names
            assert "dist/adapters.js" in names
            assert "dist/meeting.js" in names
            assert "pdf.html" in names
            assert "vendor/pdfjs/pdf.min.mjs" in names
            assert not any(name.startswith("src/") for name in names)
            assert not any("node_modules" in name for name in names)
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            assert manifest["version"] == version

    with zipfile.ZipFile(tmp_path / f"butler-translate-{version}-chrome.zip") as zf:
        chrome = json.loads(zf.read("manifest.json").decode("utf-8"))
    assert chrome["background"]["service_worker"] == "dist/background.js"
    assert "minimum_chrome_version" in chrome
    js_bundles = [cs["js"] for cs in chrome["content_scripts"]]
    assert any("dist/adapters.js" in bundle for bundle in js_bundles)
    assert any("dist/meeting.js" in bundle for bundle in js_bundles)
    assert "toggle-meeting" in chrome["commands"]

    with zipfile.ZipFile(tmp_path / f"butler-translate-{version}-firefox.zip") as zf:
        firefox = json.loads(zf.read("manifest.json").decode("utf-8"))
    assert firefox["background"] == {"scripts": ["dist/shared.js", "dist/background.js"]}
    assert "minimum_chrome_version" not in firefox
    assert firefox["browser_specific_settings"]["gecko"]["id"] == packager.FIREFOX_GECKO_ID
    assert firefox["browser_specific_settings"]["gecko"]["strict_min_version"]

    with zipfile.ZipFile(tmp_path / f"butler-translate-{version}-safari.zip") as zf:
        safari = json.loads(zf.read("manifest.json").decode("utf-8"))
    assert safari["background"]["service_worker"] == "dist/background.js"
    assert "minimum_chrome_version" not in safari


def test_firefox_background_guard_for_import_scripts():
    """Firefox 事件页没有 importScripts：background.js 必须先判断再调用。"""
    background = (EXT_DIR / "dist" / "background.js").read_text(encoding="utf-8")
    assert 'typeof importScripts === "function"' in background
