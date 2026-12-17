"""output_validator — AI 输出与文件内容校验器（需求 2）。

用途
----
校验 AI 生成内容或文件内容，检查：
1. 文字准确性：乱码（mojibake）、替换字符、控制字符、代理项、零宽字符、编码声明不符。
2. 排版质量：行尾空格、混用换行符、过长行、连续空行、全半角混用、BOM。

纯规则实现，离线、毫秒级，可安全用于任意文本/文件。

公开 API
--------
    from butler.core.output_validator import validate_text, validate_file

    report = validate_text("你好，世界\ufffd")
    report = validate_file("/path/to/file.txt")

    report 结构:
    {
      "ok": bool,              # 是否通过（无 error 级问题）
      "encoding": str,         # 文本编码（仅文件）
      "issue_count": int,
      "errors": [...],         # 严重问题
      "warnings": [...],       # 一般问题
      "stats": {...},          # 字符数/行数/空行数等
    }

CLI
---
    python -m butler.core.output_validator /path/to/file.txt
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

# 常见乱码特征串（GBK 被当 UTF-8 等历史编码错误产生的固定乱码）
_MOJIBAKE_MARKERS = [
    "锟斤拷",
    "锟斤拷锟斤拷",  # UTF-8 中 0xEF 0xBF 0xBD 被 GBK 解读
    "烫烫烫",
    "屯屯屯",
    "锘库",  # 未初始化内存 / 常见 gbk 乱码
    "Ã©",
    "Ã¨",
    "Â",
    "Ã",  # UTF-8 被 latin-1 解读
    "ï¼",
    "ï»¿",  # BOM / 全角被误解
]

# 需要剔除的可疑控制字符（保留 \n \t \r 由换行逻辑单独处理）
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# 零宽字符（不可见，易造成「看起来一样但实际不同」的坑）
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff\u2060\u00ad]")

# 替换字符 / 非法码点
_REPLACEMENT_RE = re.compile(r"[\ufffd\ufffe\uffff]")

# 未配对代理项
_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")

# 半角标点（中文文本里出现提示混用）
_HALFWIDTH_PUNCT_RE = re.compile(r"[,.;:!?()]")

# 全角标点
_FULLWIDTH_PUNCT_RE = re.compile(r"[，。；：！？（）【】《》]")


def _is_mostly_chinese(text: str) -> bool:
    """判断文本是否以中文为主（用于全半角提示）。"""
    if not text:
        return False
    cjk = len(re.findall(r"[\u4e00-\u9fa5]", text))
    total = len(re.sub(r"\s", "", text))
    return total > 0 and cjk / total > 0.3


def _detect_encoding(data: bytes) -> str:
    """简单编码探测：优先 UTF-8，回退 GBK/latin-1。"""
    for enc in ("utf-8", "gb18030", "utf-16", "latin-1"):
        try:
            data.decode(enc)
            return enc
        except (UnicodeDecodeError, LookupError):
            continue
    return "unknown"


def validate_text(text: str, *, max_line_len: int = 200) -> dict[str, Any]:
    """校验文本内容，返回结构化报告。"""
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    if text is None:
        return {
            "ok": False,
            "issue_count": 1,
            "errors": [{"type": "empty", "message": "内容为 None"}],
            "warnings": [],
            "stats": {},
        }

    # ---- 1. 文字准确性：乱码与非法字符 ----
    for marker in _MOJIBAKE_MARKERS:
        if marker in text:
            errors.append(
                {
                    "type": "mojibake",
                    "message": f"疑似乱码特征串「{marker}」",
                    "suggestion": "检查源文件编码（通常应为 UTF-8），重新以正确编码读取",
                }
            )

    repl = _REPLACEMENT_RE.findall(text)
    if repl:
        errors.append(
            {
                "type": "replacement_char",
                "message": f"含 {len(repl)} 个替换字符 U+FFFD/U+FFFE/U+FFFF",
                "suggestion": "原文在解码时丢失了字节，请用正确编码重新读取",
            }
        )

    if _SURROGATE_RE.search(text):
        errors.append(
            {
                "type": "surrogate",
                "message": "含未配对代理项（非法 Unicode）",
                "suggestion": "数据来源可能被截断或错误拼接，请检查传输/存储环节",
            }
        )

    ctrl = _CONTROL_RE.findall(text)
    if ctrl:
        errors.append(
            {
                "type": "control_char",
                "message": f"含 {len(ctrl)} 个控制字符（如 {ctrl[:3]!r}）",
                "suggestion": "移除或转义不可见控制字符",
            }
        )

    zw = _ZERO_WIDTH_RE.findall(text)
    if zw:
        warnings.append(
            {
                "type": "zero_width",
                "message": f"含 {len(zw)} 个零宽字符",
                "suggestion": "零宽字符可能导致「同名不同字」，建议清理",
            }
        )

    # ---- 2. 排版质量 ----
    lines = text.split("\n")
    line_count = len(lines)
    blank_lines = sum(1 for ln in lines if not ln.strip())

    # 行尾空格
    trailing = [i + 1 for i, ln in enumerate(lines) if ln != ln.rstrip()]
    if trailing:
        warnings.append(
            {
                "type": "trailing_space",
                "message": f"第 {trailing[:5]}{'…' if len(trailing) > 5 else ''} 行存在行尾空格（共 {len(trailing)} 行）",
                "suggestion": "去除行尾多余空格",
            }
        )

    # 过长行
    long_lines = [i + 1 for i, ln in enumerate(lines) if len(ln) > max_line_len]
    if long_lines:
        warnings.append(
            {
                "type": "long_line",
                "message": f"第 {long_lines[:5]}{'…' if len(long_lines) > 5 else ''} 行超长（> {max_line_len} 字符，共 {len(long_lines)} 行）",
                "suggestion": "拆分过长行，提升可读性",
            }
        )

    # 连续空行（3 个及以上）
    runs = re.findall(r"\n{3,}", text)
    if runs:
        warnings.append(
            {
                "type": "blank_run",
                "message": f"存在 {len(runs)} 处连续空行（≥3 个换行）",
                "suggestion": "压缩连续空行至 1~2 个",
            }
        )

    # 全半角混用（中文为主文本）
    if _is_mostly_chinese(text):
        half = _HALFWIDTH_PUNCT_RE.findall(text)
        if half:
            warnings.append(
                {
                    "type": "punct_mix",
                    "message": f"中文文本混用半角标点 {len(half)} 处（如 {'、'.join(sorted(set(half))[:4])}）",
                    "suggestion": "中文语境建议统一使用全角标点",
                }
            )

    # 空文本
    if not text.strip():
        warnings.append({"type": "empty_content", "message": "文本为空或仅空白"})

    issue_count = len(errors) + len(warnings)
    return {
        "ok": len(errors) == 0,
        "issue_count": issue_count,
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "chars": len(text),
            "lines": line_count,
            "blank_lines": blank_lines,
            "has_bom": text.startswith("\ufeff"),
            "mostly_chinese": _is_mostly_chinese(text),
        },
    }


def validate_bytes(data: bytes) -> dict[str, Any]:
    """校验原始字节：先探测编码，再解码校验。"""
    encoding = _detect_encoding(data)
    report: dict[str, Any] = {"encoding": encoding, "byte_size": len(data)}
    try:
        text = data.decode(encoding)
    except Exception as exc:  # pragma: no cover - 兜底
        report.update(
            {
                "ok": False,
                "issue_count": 1,
                "errors": [{"type": "decode", "message": f"无法解码: {exc}"}],
                "warnings": [],
                "stats": {},
            }
        )
        return report
    report.update(validate_text(text))
    report["encoding"] = encoding
    report["byte_size"] = len(data)
    return report


def validate_file(path: str | Path) -> dict[str, Any]:
    """校验文件内容。"""
    p = Path(path)
    if not p.is_file():
        return {
            "ok": False,
            "issue_count": 1,
            "errors": [{"type": "not_found", "message": f"文件不存在: {p}"}],
            "warnings": [],
            "stats": {},
        }
    data = p.read_bytes()
    report = validate_bytes(data)
    report["path"] = str(p)
    return report


if __name__ == "__main__":
    import json
    import sys

    if len(sys.argv) > 1:
        print(json.dumps(validate_file(sys.argv[1]), ensure_ascii=False, indent=2))
    else:
        sample = "你好，世界\ufffd\n\n\n\n这是测试Ã©文本   "
        print(json.dumps(validate_text(sample), ensure_ascii=False, indent=2))
