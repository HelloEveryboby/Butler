#!/usr/bin/env python3
"""把 Butler Translate 扩展打包为 Chrome / Firefox / Safari 三个浏览器版本。

用法：
    python3 frontend/translate/scripts/package_browsers.py \
        --out frontend/translate/build

产物：
    build/butler-translate-<version>-chrome.zip
    build/butler-translate-<version>-firefox.zip
    build/butler-translate-<version>-safari.zip

差异：
    - Chrome：原样使用 manifest.json（MV3 service_worker）；
    - Firefox：MV3 事件页使用 background.scripts = ["dist/shared.js", "dist/background.js"]，
      并写入 browser_specific_settings.gecko（id + strict_min_version 121）；
    - Safari：去掉 minimum_chrome_version，MV3 service_worker 结构交给
      macOS 上的 `xcrun safari-web-extension-converter` 转成 Xcode 工程。
"""

from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

EXT_DIR = Path(__file__).resolve().parents[1]

# 运行时需要的文件/目录；src、scripts、node_modules、package*.json 不随扩展分发
RUNTIME_ENTRIES = [
    "manifest.json",
    "popup.html",
    "options.html",
    "pdf.html",
    "content.css",
    "pdf-viewer.js",
    "dist",
    "vendor",
]

FIREFOX_GECKO_ID = "butler-translate@butler.local"


def _iter_runtime_files(ext_dir: Path) -> list[Path]:
    files: list[Path] = []
    for entry in RUNTIME_ENTRIES:
        path = ext_dir / entry
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            for child in sorted(path.rglob("*")):
                if child.is_file() and "__pycache__" not in child.parts:
                    files.append(child)
    return files


def build_manifests(ext_dir: Path) -> dict[str, dict]:
    base = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))
    chrome = json.loads(json.dumps(base))

    firefox = json.loads(json.dumps(base))
    firefox.pop("minimum_chrome_version", None)
    # Firefox MV3 使用事件页，background 必须是 scripts 列表（shared.js 先加载好命名空间）
    firefox["background"] = {"scripts": ["dist/shared.js", "dist/background.js"]}
    settings = firefox.setdefault("browser_specific_settings", {})
    settings["gecko"] = {
        "id": FIREFOX_GECKO_ID,
        "strict_min_version": "121.0",
    }

    safari = json.loads(json.dumps(base))
    safari.pop("minimum_chrome_version", None)

    return {"chrome": chrome, "firefox": firefox, "safari": safari}


def package_browsers(ext_dir: Path = EXT_DIR, out_dir: Path | None = None) -> dict:
    ext_dir = Path(ext_dir).resolve()
    out_dir = Path(out_dir) if out_dir else ext_dir / "build"
    out_dir.mkdir(parents=True, exist_ok=True)

    manifests = build_manifests(ext_dir)
    version = str(manifests["chrome"].get("version") or "0.0.0")
    files = _iter_runtime_files(ext_dir)
    if not files:
        raise RuntimeError(f"没有找到可打包的扩展文件：{ext_dir}")

    outputs: dict[str, dict] = {}
    for browser, manifest in manifests.items():
        zip_path = out_dir / f"butler-translate-{version}-{browser}.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for file in files:
                arcname = file.relative_to(ext_dir).as_posix()
                if arcname == "manifest.json":
                    zf.writestr(
                        arcname,
                        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                    )
                else:
                    zf.write(file, arcname)
        outputs[browser] = {
            "path": str(zip_path),
            "version": version,
            "files": len(files),
            "bytes": zip_path.stat().st_size,
            "background": manifest.get("background"),
            "gecko_id": manifest.get("browser_specific_settings", {})
            .get("gecko", {})
            .get("id"),
        }
    return outputs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="打包 Butler Translate 多浏览器扩展")
    parser.add_argument("--out", default=str(EXT_DIR / "build"), help="输出目录")
    args = parser.parse_args(argv)
    outputs = package_browsers(EXT_DIR, Path(args.out))
    print(json.dumps(outputs, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
