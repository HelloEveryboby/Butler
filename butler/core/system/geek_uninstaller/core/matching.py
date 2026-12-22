"""软件名匹配：宁可漏报，不可错删。

Geek 这类工具的残留判定靠「名字像」，但一删就是几百 MB 的真实目录。
这里把匹配收成三条规则，并且**只用于生成候选**，删除前还要过路径守卫与人工勾选：

1. 归一化后完全相同 → 3 分（"Steam" == "Steam"）
2. 候选是目标的完整尾部词序列且长度 ≥ 4 → 2 分（目标 "Visual Studio Code"，候选 "Code"）
3. 候选与目标互为完整词序列（不在意大小写与分隔符）→ 2 分（"Notepad++" 与 "notepad"）

短名（< 4 字符）只认完全相等，避免卸载 "Go" 时把 "google" 一起带走。
"""

from __future__ import annotations

import re

MIN_FUZZY_LEN = 4

# 这些词在软件名里没有区分度，参与匹配只会放大误判
NOISE = {
    "the",
    "app",
    "application",
    "client",
    "desktop",
    "setup",
    "installer",
    "x64",
    "x86",
    "win32",
    "win64",
    "32",
    "64",
    "bit",
    "beta",
    "stable",
    "release",
    "free",
    "pro",
    "professional",
}

_SPLIT = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")


def normalize(text: str) -> str:
    """小写、去掉分隔符与常见后缀，只保留字母数字与汉字。"""
    return "".join(_SPLIT.split((text or "").lower()))


def tokens(text: str) -> list[str]:
    """切成有意义的词：去掉噪声词与纯数字版本号。"""
    raw = [t for t in _SPLIT.split((text or "").lower()) if t]
    return [t for t in raw if t not in NOISE and not t.isdigit()]


def match_score(candidate: str, target: str) -> int:
    """0 = 不匹配，3 = 完全相同，2 = 可信的部分匹配。"""
    c_norm, t_norm = normalize(candidate), normalize(target)
    if not c_norm or not t_norm:
        return 0
    if c_norm == t_norm:
        return 3

    c_tokens, t_tokens = tokens(candidate), tokens(target)
    if not c_tokens or not t_tokens:
        return 0

    # 候选就是目标的尾部词（"Code" ← "Visual Studio Code"）
    if len(c_tokens) <= len(t_tokens) and c_tokens == t_tokens[-len(c_tokens) :]:
        return 2 if len(c_norm) >= MIN_FUZZY_LEN else 0

    # 词序列一致，只是分隔符/大小写不同（"Notepad++" vs "notepad"）
    if c_tokens == t_tokens and len(c_norm) >= MIN_FUZZY_LEN:
        return 2

    return 0


def is_match(candidate: str, target: str) -> bool:
    """生成候选时用这个：只接受 3/2 分，不做子串包含。"""
    return match_score(candidate, target) >= 2


def best_of(candidates: list[str], target: str) -> tuple[str, int] | None:
    """在一组名字里挑最匹配的一个，用于「用户输入模糊名 → 定位软件」。"""
    scored = [(c, match_score(c, target)) for c in candidates]
    scored = [item for item in scored if item[1] >= 2]
    if not scored:
        return None
    scored.sort(key=lambda item: (-item[1], len(item[0])))
    return scored[0]
