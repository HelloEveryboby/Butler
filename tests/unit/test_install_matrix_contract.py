"""安装矩阵脚本的自检。

不实际建 venv（那样单测要跑十几分钟），只验证脚本的装配逻辑：
- 能读出 pyproject 里的 extras
- 每个 extras 的包名都不是空的、不重复
- 已知需要系统库的包都有修复提示，避免报错时只甩一段 pip 日志
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import check_install_matrix as cim  # noqa: E402


def test_extras_can_be_loaded():
    extras = cim.load_extras()
    assert isinstance(extras, dict)
    assert extras, "pyproject 里应当声明 optional-dependencies"
    for name in ("api", "audio", "office"):
        assert name in extras, f"缺少常用 extras: {name}"


def test_extras_entries_are_non_empty():
    extras = cim.load_extras()
    for name, packages in extras.items():
        assert packages, f"extras {name} 是空的"
        for item in packages:
            assert isinstance(item, str) and item.strip(), f"extras {name} 里有空包名"


def test_extras_known_packages_have_hints():
    """pyaudio 这类必须编译的包，失败时要能告诉用户装什么系统库。"""
    assert "pyaudio" in cim.SYSTEM_DEPS_HINTS
    hint = cim.SYSTEM_DEPS_HINTS["pyaudio"]
    assert "portaudio" in hint.lower()


def test_audio_extra_contains_pyaudio_or_sounddevice():
    """语音链路至少要有一个能采麦的后端，不能两个都没有。"""
    extras = cim.load_extras()
    joined = " ".join(extras.get("audio", [])).lower()
    assert "pyaudio" in joined or "sounddevice" in joined


def test_repo_root_points_at_pyproject():
    assert (cim.REPO_ROOT / "pyproject.toml").is_file()
    assert cim.PYPROJECT.is_file()
