"""语速跟随：让 Butler 说话的快慢跟着对方走。

笔记里的原话是"说话时语速要跟已说话者的语速一样"。做法分三步：

1. 从这段识别结果里量出对方语速（中文按字、英文按词，单位每分钟）；
2. 拿它跟 TTS 的"标准语速"比，得出倍率；
3. 倍率夹在 0.75–1.35 之间再量化到 0.05，避免一句话快得听不清、
   或者慢到像卡带——跟随是为了顺耳，不是为了复刻。

M35 端只播主机下发的 WAV，所以变速必须在这里做完（时间伸缩、保持音高），
不要交给固件重采样：那会整体变调，男声播成童声。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: 中文 TTS 的标准语速（字/分钟）。常见合成引擎 4 字/秒上下。
ZH_BASE_CPM = 240.0
#: 英文 TTS 的标准语速（词/分钟）。
EN_BASE_WPM = 150.0

MIN_SPEED = 0.75
MAX_SPEED = 1.35
QUANTUM = 0.05

_CJK = re.compile(r"[\u4e00-\u9fff]")
_WORD = re.compile(r"[A-Za-z0-9']+")


@dataclass
class RateReading:
    value: float          # 每分钟字数或词数
    unit: str             # "cpm" 中文 | "wpm" 英文
    chars: int
    words: int
    duration_s: float

    @property
    def baseline(self) -> float:
        return ZH_BASE_CPM if self.unit == "cpm" else EN_BASE_WPM


@dataclass
class SpeedMatch:
    speed: float
    reading: RateReading
    clamped: bool

    def summary(self) -> str:
        unit = "字/分" if self.reading.unit == "cpm" else "词/分"
        note = "（已限幅）" if self.clamped else ""
        return f"对方 {self.reading.value:.0f} {unit} → 语速倍率 {self.speed:.2f}{note}"


def count_units(text: str) -> tuple[int, int]:
    """返回 (汉字数, 英文词数)。中英混排时按字符量决定以哪个为主。"""
    return len(_CJK.findall(text or "")), len(_WORD.findall(text or ""))


def measure(text: str, duration_s: float) -> RateReading | None:
    """量一段话的语速；时长无效或没有内容时返回 None（此时沿用默认语速）。"""
    if not text or not duration_s or duration_s <= 0:
        return None
    chars, words = count_units(text)
    if chars == 0 and words == 0:
        return None
    # 中英混排：谁占的"信息量"多用谁的口径（汉字 1 个 ≈ 英文 1.6 词）
    if chars * 1.0 >= words * 0.6:
        return RateReading(chars / duration_s * 60.0, "cpm", chars, words, duration_s)
    return RateReading(words / duration_s * 60.0, "wpm", chars, words, duration_s)


def _quantize(value: float) -> float:
    return round(round(value / QUANTUM) * QUANTUM, 2)


def speed_for(reading: RateReading) -> SpeedMatch:
    """把语速读数换算成 TTS 倍率。"""
    baseline = reading.baseline
    raw = reading.value / baseline if baseline > 0 else 1.0
    clamped = raw < MIN_SPEED or raw > MAX_SPEED
    speed = _quantize(max(MIN_SPEED, min(MAX_SPEED, raw)))
    return SpeedMatch(speed=speed, reading=reading, clamped=clamped)


def match(text: str, duration_s: float) -> SpeedMatch | None:
    """一步到位：文本 + 这段音频时长 → 语速倍率；量不出来返回 None。"""
    reading = measure(text, duration_s)
    return speed_for(reading) if reading else None


def tts_kwargs(text: str, duration_s: float, engine: str = "generic") -> dict:
    """给语音合成调用准备的参数；量不出来就返回空 dict，让引擎用默认值。"""
    result = match(text, duration_s)
    if not result:
        return {}
    key = {"azure": "rate", "openai": "speed", "edge": "rate"}.get(engine, "speed")
    if key == "rate":
        # SSML 的 rate 用百分比字符串
        return {"rate": f"{int(round((result.speed - 1.0) * 100)):+d}%"}
    return {"speed": result.speed}
