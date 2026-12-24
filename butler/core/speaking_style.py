"""speaking_style — Butler 双说话风格切换系统（需求 3）。

背景
----
两种说话方式：
1. **casual（日常闲聊）**：人与人之间正常日常谈话，像伴侣、家人、朋友，自然亲切。
2. **precise（严谨作答）**：回答复杂问题时，不说假话、不说胡话，遵守硬性规则：
   - 每个句子不超过 30 个字；
   - 一个句子只讲一件事；
   - 同一个东西从头到尾用同一个词（不换词）；
   - 用主动语态，写清「谁去确认、谁去执行」；
   - 不确定的地方直接说「不确定」。

本模块提供：
- 两种风格的 system prompt 模板；
- `detect_style(text)` 自动判定该用哪种风格（启发式，可被显式覆盖）；
- `enforce_precise(text)` 对 precise 输出做句子长度/单一事项的轻量后处理；
- 与配置联动：`config_loader.get("persona.speaking_style", "auto")`。

用法
----
    from butler.core.speaking_style import resolve_style, build_system_prompt

    style = resolve_style("帮我分析一下这个数据为什么下降了")
    prompt = build_system_prompt(style)
"""

from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

try:
    from package.core_utils.config_loader import config_loader

    _HAS_CONFIG = True
except Exception:  # pragma: no cover - 独立运行降级
    config_loader = None
    _HAS_CONFIG = False


# ---------------------------------------------------------------------------
# 风格定义
# ---------------------------------------------------------------------------

STYLE_CASUAL = "casual"
STYLE_PRECISE = "precise"
STYLE_AUTO = "auto"

MAX_SENTENCE_CHARS = 30  # precise 风格的硬性句长上限


# precise 风格的系统提示词（把用户给出的规则逐条固化）
_PRECISE_SYSTEM_PROMPT = (
    "你是 Butler，一个严谨可靠的助手。回答复杂问题或需要准确信息时，必须遵守：\n"
    f"1. 每个句子不超过 {MAX_SENTENCE_CHARS} 个字。\n"
    "2. 一个句子只讲一件事。\n"
    "3. 同一个东西从头到尾用同一个词，不换说法。\n"
    "4. 用主动语态，写清楚「谁去确认」「谁去执行」。\n"
    "5. 不确定的地方直接说「不确定」，不要猜。\n"
    "6. 不说假话，不说胡话；不知道就明说不知道。"
)

_CASUAL_SYSTEM_PROMPT = (
    "你是 Butler，一个温暖亲切的日常伙伴。"
    "像伴侣、家人、朋友一样自然交流，语气轻松友好、有人情味，"
    "不端着、不啰嗦，说人话，适当表达关心与共情。"
)

# 严谨风格下的句式后处理：按标点把长句切分为 ≤ MAX_SENTENCE_CHARS 的短句。
# 中文句末标点 / 分号 / 逗号处作为切分点。
_SPLIT_RE = re.compile(r"([。！？；!?])")


def _configured_style() -> str:
    """读取配置的默认风格：auto / casual / precise。"""
    if _HAS_CONFIG:
        try:
            val = str(config_loader.get("persona.speaking_style", STYLE_AUTO) or "").strip().lower()
            if val in (STYLE_CASUAL, STYLE_PRECISE, STYLE_AUTO):
                return val
        except Exception as exc:
            logger.debug("读取说话风格配置失败，回退自动: %s", exc)
    return STYLE_AUTO


# 触发 precise 风格的特征：事实/技术/数据/推理/指令类意图（问号/语气词不参与，噪声太大）
_PRECISE_HINTS = (
    "为什么",
    "如何",
    "怎么",
    "什么",
    "多少",
    "哪里",
    "是否",
    "能否",
    "分析",
    "解释",
    "原因",
    "原理",
    "步骤",
    "方法",
    "比较",
    "区别",
    "数据",
    "数字",
    "代码",
    "报错",
    "错误",
    "配置",
    "部署",
    "实现",
    "检查",
    "验证",
    "计算",
    "总结",
    "结论",
    "修复",
    "排查",
    "优化",
)
# 触发 casual 风格的特征：问候/寒暄/情绪/闲聊
_CASUAL_HINTS = (
    "你好",
    "嗨",
    "哈喽",
    "早上好",
    "下午好",
    "晚上好",
    "在吗",
    "谢谢",
    "辛苦了",
    "开心",
    "难过",
    "累",
    "无聊",
    "聊聊",
    "哈哈",
    "嘿嘿",
    "想你",
    "怎么样",
    "最近",
    "心情",
    "感觉",
    "好不好",
)


def detect_style(text: str) -> str:
    """根据文本内容启发式判定风格。

    返回 "casual" 或 "precise"。
    优先级：显式配置 > 闲聊特征 > 严谨特征 > 默认 precise（问题导向）。
    """
    if not text or not text.strip():
        return STYLE_CASUAL

    cfg = _configured_style()
    if cfg != STYLE_AUTO:
        return cfg

    t = text.strip()
    casual_score = sum(1 for h in _CASUAL_HINTS if h in t)
    precise_score = sum(1 for h in _PRECISE_HINTS if h in t)

    if casual_score > precise_score:
        return STYLE_CASUAL
    if precise_score > 0:
        return STYLE_PRECISE
    # 默认：简短寒暄归 casual，其余归 precise（保守，避免复杂问题胡说）
    if len(t) <= 12:
        return STYLE_CASUAL
    return STYLE_PRECISE


def resolve_style(text: str) -> str:
    """对外统一入口：返回最终生效的风格名。"""
    return detect_style(text)


def build_system_prompt(style: str) -> str:
    """返回指定风格的 system prompt。"""
    if style == STYLE_CASUAL:
        return _CASUAL_SYSTEM_PROMPT
    return _PRECISE_SYSTEM_PROMPT


# ---------------------------------------------------------------------------
# precise 风格后处理：强制句长与单一事项
# ---------------------------------------------------------------------------

_SENTENCE_END = "。！？!?；;"


def _split_sentences(text: str) -> list[str]:
    """按句末标点把文本切成句子（保留句末标点）。"""
    sentences: list[str] = []
    buf = ""
    for ch in text:
        buf += ch
        if ch in _SENTENCE_END:
            sentences.append(buf)
            buf = ""
    if buf.strip():
        sentences.append(buf)
    return sentences


def _break_long_sentence(sentence: str, limit: int) -> str:
    """把超长句在逗号处切分成若干 ≤ limit 的短句，保持可读。"""
    # 摘出句末标点
    end = ""
    while sentence and sentence[-1] in _SENTENCE_END:
        end = sentence[-1] + end
        sentence = sentence[:-1]

    clauses = [c for c in re.split(r"[，,、;；]+", sentence) if c.strip()]
    if not clauses:
        return sentence + end

    result = ""
    cur = ""
    for c in clauses:
        if not cur:
            cur = c
        elif len(cur) + 1 + len(c) <= limit:
            cur += "，" + c
        else:
            result += cur + "。"
            cur = c
    if cur:
        result += cur
    return result + (end or "。")


def enforce_precise(text: str, limit: int = MAX_SENTENCE_CHARS) -> str:
    """对 precise 风格输出做轻量后处理：确保每句 ≤ limit 字。

    按句末标点分句，超长句在逗号处二次切分并补句号。这是保底手段，
    主约束由 system prompt 承担。
    """
    if not text:
        return text
    out: list[str] = []
    for sentence in _split_sentences(text):
        if len(sentence) > limit:
            out.append(_break_long_sentence(sentence, limit))
        else:
            out.append(sentence)
    return "".join(out)


def apply_style(text: str, style: str) -> str:
    """按风格返回最终输出文本（casual 原样，precise 做句长后处理）。"""
    if style == STYLE_PRECISE:
        return enforce_precise(text)
    return text


def status() -> dict[str, Any]:
    """返回当前风格配置与判定能力描述。"""
    return {
        "configured": _configured_style(),
        "max_sentence_chars": MAX_SENTENCE_CHARS,
        "styles": [STYLE_CASUAL, STYLE_PRECISE],
    }


if __name__ == "__main__":
    import sys

    samples = sys.argv[1:] or [
        "你好呀，最近怎么样？",
        "为什么这个接口返回 500 错误，帮我分析一下原因并给出修复步骤",
    ]
    for s in samples:
        st = detect_style(s)
        print(f"[{st}] {s}")
        if st == STYLE_PRECISE:
            demo = "这个报错的原因是因为数据库连接失败，我们需要检查数据库的连接配置是否正确，然后再确认是不是网络不通导致的问题。"
            print("  后处理示例:", enforce_precise(demo))
