"""朗读语速：范围、步进量化，以及写回 config.yaml 的默认语速。

TUI 进度条滑块、朗读服务和脚本解析共用这一套口径：0.500x–2.000x，精度 0.001x（三位小数）。

写回配置只改 ``reading.default_rate`` 那一行，保留 config.yaml 里的注释、空行
和 ``${ENV:-default}`` 占位符。不能直接 ``config_loader.set(..., persist=True)``：
那条路径会把整份模型 dump 回去，注释和占位符会被一起冲掉。
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger("ReadingRate")

MIN_RATE = 0.5
MAX_RATE = 2.0
RATE_STEP = 0.001
RATE_DECIMALS = 3

_READING_BLOCK = re.compile(r"^reading\s*:\s*(?:#.*)?$")
_RATE_LINE = re.compile(r"^(?P<indent>[ \t]+)default_rate\s*:\s*[^#\n]*?(?P<comment>\s*#.*)?$")


def snap_rate(value: Any, default: float = 1.0) -> float:
    """把任意输入收成合法语速：夹在 [0.5, 2.0]，对齐 0.001 精度（三位小数）。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = float(default)
    number = max(MIN_RATE, min(MAX_RATE, number))
    steps = round((number - MIN_RATE) / RATE_STEP)
    return round(min(MAX_RATE, MIN_RATE + steps * RATE_STEP), RATE_DECIMALS)


def rate_ratio(rate: float) -> float:
    """语速 → 0..1 的进度条占比。"""
    return (snap_rate(rate) - MIN_RATE) / (MAX_RATE - MIN_RATE)


def rate_from_ratio(ratio: float) -> float:
    """进度条占比 → 语速（对齐步进）。"""
    try:
        ratio = float(ratio)
    except (TypeError, ValueError):
        ratio = 0.0
    ratio = max(0.0, min(1.0, ratio))
    return snap_rate(MIN_RATE + ratio * (MAX_RATE - MIN_RATE))


def format_rate(rate: float) -> str:
    """1.0 → ``1.0``，1.05 → ``1.05``，1.234 → ``1.234``（写进 YAML 的数字）。"""
    text = f"{snap_rate(rate):.3f}".rstrip("0")
    return text + "0" if text.endswith(".") else text


def _replace_rate_line(text: str, value: str) -> str:
    """只改 reading 段里的 default_rate 行；没有就补一行，别的原样保留。"""
    lines = text.splitlines(keepends=True)
    start = None
    for i, line in enumerate(lines):
        if _READING_BLOCK.match(line.rstrip("\r\n")):
            start = i
            break
    if start is None:
        sep = "" if not text or text.endswith("\n") else "\n"
        return f"{text}{sep}reading:\n  default_rate: {value}\n"

    end = len(lines)
    for j in range(start + 1, len(lines)):
        stripped = lines[j].rstrip("\r\n")
        if stripped and not stripped[0].isspace():
            end = j
            break

    for k in range(start + 1, end):
        match = _RATE_LINE.match(lines[k].rstrip("\r\n"))
        if match:
            indent = match.group("indent")
            comment = match.group("comment") or ""
            newline = "\n" if lines[k].endswith("\n") else ""
            lines[k] = f"{indent}default_rate: {value}{comment}{newline}"
            return "".join(lines)

    # reading 段存在但没有 default_rate：按段内现有缩进插到段尾
    indent = "  "
    for k in range(start + 1, end):
        if lines[k].strip():
            indent = lines[k][: len(lines[k]) - len(lines[k].lstrip(" \t"))]
            break
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    lines.insert(end, f"{indent}default_rate: {value}\n")
    return "".join(lines)


def save_default_rate(rate: float, path: str | Path | None = None) -> float:
    """把语速写回 config.yaml 的 ``reading.default_rate``（保留注释）。

    只给自定义 ``path`` 时不碰进程内的配置单例；默认路径会同步内存里的
    ``config_loader``，这样随后打开的朗读不用重启就能读到新语速。
    返回收整后的语速值。
    """
    value = snap_rate(rate)
    target = Path(path) if path is not None else None
    if target is None:
        try:
            from butler.core.constants import SYSTEM_CONFIG_YAML

            target = SYSTEM_CONFIG_YAML
        except Exception as exc:  # 配置路径拿不到就只留内存更新
            logger.warning("读取配置路径失败，语速未落盘: %s", exc)
            target = None

    if target is not None:
        try:
            original = target.read_text(encoding="utf-8") if target.exists() else ""
            updated = _replace_rate_line(original, format_rate(value))
            if updated != original:
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp = target.with_name(f".{target.name}.tmp")
                tmp.write_text(updated, encoding="utf-8")
                if target.exists():
                    with contextlib.suppress(OSError):
                        os.chmod(tmp, target.stat().st_mode & 0o7777)
                os.replace(tmp, target)
        except OSError as exc:
            logger.warning("写回朗读语速失败（仅本次生效）: %s", exc)

    if path is None:
        try:
            from package.core_utils.config_loader import config_loader

            config_loader.set("reading.default_rate", value, persist=False)
        except Exception as exc:
            logger.debug("同步内存配置里的朗读语速失败: %s", exc)
    return value


def load_default_rate() -> float:
    """读当前配置里的默认语速（读不到按 1.0）。"""
    try:
        from package.core_utils.config_loader import config_loader

        return snap_rate(config_loader.get("reading.default_rate", 1.0))
    except Exception:
        return 1.0
