"""Butler：本地优先的办公助手。

版本号只有一个来源：仓库根目录的 ``VERSION`` 文件。
打包脚本、面板、``butler upgrade`` 都从这里读，避免三处各写一份。
"""

from __future__ import annotations

from pathlib import Path


def _read_version() -> str:
    candidate = Path(__file__).resolve().parent.parent / "VERSION"
    try:
        text = candidate.read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0.0"
    return text or "0.0.0"


__version__ = _read_version()
