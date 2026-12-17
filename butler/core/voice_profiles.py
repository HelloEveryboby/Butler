"""voice_profiles — Butler 音色档案与韵律调控（需求 5 + 6）。

能力
----
1. **贾维斯音色**：内置 `jarvis` 档案，模仿《钢铁侠》国语版贾维斯——沉稳、冷静、
   语速稍慢、音调偏低；支持替换成任意 edge-tts 神经音色，或自定义。
2. **男女音色切换**：内置男/女声档案，可一键切换。
3. **韵律调控**：语速（rate）、音调（pitch）、音量（volume）三项可调；
   提供「情感 → 韵律」映射（高兴→偏高偏快、悲伤→偏低偏慢、愤怒→偏快偏响等），
   让语音具备更强情感表达，模块可复用于朗读程序。

TTS 后端
--------
默认走 edge-tts（微软神经音色，免费、无需 API Key，需联网）。失败时优雅降级。

用法
----
    from butler.core.voice_profiles import get_profile, synthesize

    profile = get_profile("jarvis")
    await synthesize("早上好，先生。", "jarvis", "/tmp/out.mp3")

    list_profiles()
    create_custom_profile("我的音色", voice="zh-CN-YunxiNeural", rate="-5%", pitch="+0Hz")
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict, dataclass
from typing import Any

logger = logging.getLogger("VoiceProfiles")

# ---------------------------------------------------------------------------
# 数据模型
# ---------------------------------------------------------------------------


@dataclass
class VoiceProfile:
    """一个音色档案。"""

    name: str
    voice: str  # edge-tts 音色名（如 zh-CN-YunxiNeural）
    gender: str = "male"  # male / female / neutral
    rate: str = "+0%"  # 语速，如 -10% / +0% / +20%
    pitch: str = "+0Hz"  # 音调，如 -5Hz / +0Hz / +8Hz
    volume: str = "+0%"  # 音量，如 +0%
    description: str = ""
    custom: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# 内置音色档案
# ---------------------------------------------------------------------------
# edge-tts 中文（普通话）可用音色（节选）：
#   男声：Yunxi(活泼) / Yunyang(专业可靠) / Yunjian(沉稳,有声书) / Yunfeng(沉稳)
#         Yunhao(少年) / Yunxia / Yunye(严肃)
#   女声：Xiaoxiao(温柔) / Xiaoyi / Xiaochen(沉静) / Xiaohan / Xiaomeng(甜)
#         Xiaomo / Xiaoqiu / Xiaorui / Xiaoshuang / Xiaoxuan / Xiaoyan / Xiaozhen
BUILTIN_PROFILES: dict[str, VoiceProfile] = {
    # 贾维斯：沉稳、冷静、偏低、语速略慢的管家男声
    "jarvis": VoiceProfile(
        name="jarvis",
        voice="zh-CN-YunjianNeural",
        gender="male",
        rate="-8%",
        pitch="-3Hz",
        volume="+0%",
        description="贾维斯：沉稳冷静的管家男声（《钢铁侠》国语版风格）",
    ),
    "male": VoiceProfile(
        name="male",
        voice="zh-CN-YunxiNeural",
        gender="male",
        rate="+0%",
        pitch="+0Hz",
        description="标准男声（阳光自然）",
    ),
    "female": VoiceProfile(
        name="female",
        voice="zh-CN-XiaoxiaoNeural",
        gender="female",
        rate="+0%",
        pitch="+0Hz",
        description="标准女声（温柔自然）",
    ),
    "butler_male": VoiceProfile(
        name="butler_male",
        voice="zh-CN-YunyangNeural",
        gender="male",
        rate="-2%",
        pitch="-1Hz",
        description="专业可靠男声（新闻播报感）",
    ),
    "gentle_female": VoiceProfile(
        name="gentle_female",
        voice="zh-CN-XiaochenNeural",
        gender="female",
        rate="-4%",
        pitch="+1Hz",
        description="沉静温柔女声",
    ),
}


# ---------------------------------------------------------------------------
# 情感 -> 韵律映射
# ---------------------------------------------------------------------------
# 各情感对语速/音调/音量的相对调整（叠加在基础档案上）
EMOTION_PROSODY: dict[str, dict[str, str]] = {
    "neutral": {"rate": "+0%", "pitch": "+0Hz", "volume": "+0%"},
    "happy": {"rate": "+12%", "pitch": "+6Hz", "volume": "+5%"},
    "sad": {"rate": "-12%", "pitch": "-4Hz", "volume": "-5%"},
    "angry": {"rate": "+10%", "pitch": "+3Hz", "volume": "+15%"},
    "gentle": {"rate": "-6%", "pitch": "-1Hz", "volume": "-3%"},
    "excited": {"rate": "+18%", "pitch": "+8Hz", "volume": "+10%"},
    "serious": {"rate": "-4%", "pitch": "-2Hz", "volume": "+0%"},
    "whisper": {"rate": "-15%", "pitch": "-5Hz", "volume": "-20%"},
}


# ---------------------------------------------------------------------------
# 档案管理
# ---------------------------------------------------------------------------

_custom_profiles: dict[str, VoiceProfile] = {}


def list_profiles() -> list[dict[str, Any]]:
    """列出全部音色档案（内置 + 自定义）。"""
    merged = {**BUILTIN_PROFILES, **_custom_profiles}
    return [p.to_dict() for p in merged.values()]


def get_profile(name: str) -> VoiceProfile | None:
    """按名称获取音色档案；未知返回 None。"""
    return _custom_profiles.get(name) or BUILTIN_PROFILES.get(name)


def get_profiles_by_gender(gender: str) -> list[dict[str, Any]]:
    """按性别筛选档案。"""
    merged = {**BUILTIN_PROFILES, **_custom_profiles}
    return [p.to_dict() for p in merged.values() if p.gender == gender]


def create_custom_profile(
    name: str,
    voice: str,
    gender: str = "male",
    rate: str = "+0%",
    pitch: str = "+0Hz",
    volume: str = "+0%",
    description: str = "",
) -> VoiceProfile:
    """创建/覆盖自定义音色（替换成其他音色）。"""
    profile = VoiceProfile(
        name=name,
        voice=voice,
        gender=gender,
        rate=rate,
        pitch=pitch,
        volume=volume,
        description=description or "自定义音色",
        custom=True,
    )
    _custom_profiles[name] = profile
    return profile


def delete_custom_profile(name: str) -> bool:
    """删除自定义音色（内置不可删）。"""
    if name in BUILTIN_PROFILES:
        return False
    return _custom_profiles.pop(name, None) is not None


# ---------------------------------------------------------------------------
# 韵律叠加
# ---------------------------------------------------------------------------


def _merge_prosody(
    rate: str, pitch: str, volume: str, overlay: dict[str, str]
) -> tuple[str, str, str]:
    """把情感 overlay 叠加到基础韵律上（解析数值并相加）。"""

    def _num(s: str) -> int:
        s = str(s).strip().rstrip("%Hz")  # rstrip 参数是字符集合：%、H、z
        try:
            return int(s)
        except ValueError:
            return 0

    def _fmt_rate(v: int) -> str:
        return f"{v:+d}%"

    def _fmt_pitch(v: int) -> str:
        return f"{v:+d}Hz"

    def _fmt_vol(v: int) -> str:
        return f"{v:+d}%"

    r = _num(rate) + _num(overlay.get("rate", "+0%"))
    p = _num(pitch) + _num(overlay.get("pitch", "+0Hz"))
    v = _num(volume) + _num(overlay.get("volume", "+0%"))
    return _fmt_rate(r), _fmt_pitch(p), _fmt_vol(v)


def resolve_prosody(profile: VoiceProfile, emotion: str = "neutral") -> dict[str, str]:
    """解析最终韵律（基础档案 + 情感叠加）。"""
    overlay = EMOTION_PROSODY.get(emotion, EMOTION_PROSODY["neutral"])
    rate, pitch, volume = _merge_prosody(profile.rate, profile.pitch, profile.volume, overlay)
    return {"rate": rate, "pitch": pitch, "volume": volume}


# ---------------------------------------------------------------------------
# 合成
# ---------------------------------------------------------------------------


async def _synthesize_async(
    text: str,
    voice: str,
    rate: str,
    pitch: str,
    volume: str,
    output: str,
) -> bool:
    import edge_tts

    communicate = edge_tts.Communicate(
        text=text,
        voice=voice,
        rate=rate,
        pitch=pitch,
        volume=volume,
    )
    await communicate.save(output)
    return True


async def synthesize(
    text: str,
    profile_name: str,
    output: str,
    emotion: str = "neutral",
) -> dict[str, Any]:
    """用指定音色档案合成语音到文件。

    返回 {'ok': bool, 'output': str, 'profile': ..., 'prosody': {...}, 'error': ...}
    """
    profile = get_profile(profile_name)
    if profile is None:
        return {"ok": False, "error": f"未知音色: {profile_name}", "output": output}

    prosody = resolve_prosody(profile, emotion)
    try:
        await _synthesize_async(
            text,
            profile.voice,
            prosody["rate"],
            prosody["pitch"],
            prosody["volume"],
            output,
        )
        return {
            "ok": True,
            "output": output,
            "profile": profile.to_dict(),
            "prosody": prosody,
        }
    except Exception as exc:
        logger.error("语音合成失败: %s", exc)
        return {"ok": False, "error": f"合成失败: {exc}", "output": output}


def synthesize_sync(
    text: str, profile_name: str, output: str, emotion: str = "neutral"
) -> dict[str, Any]:
    """同步包装，便于在非 async 上下文调用。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(synthesize(text, profile_name, output, emotion))
    # 已有运行中的 loop：在新线程里跑
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(1) as ex:
        return ex.submit(asyncio.run, synthesize(text, profile_name, output, emotion)).result()


def gender_switch(profile_name: str, gender: str) -> str:
    """按性别切换：返回目标性别的档案名。

    gender ∈ {male, female}。若当前档案已是指定性别则原样返回；
    否则返回该性别的默认档案名（male -> "male"，female -> "female"）。
    """
    profile = get_profile(profile_name)
    if profile and profile.gender == gender:
        return profile_name
    return "male" if gender == "male" else "female"


if __name__ == "__main__":
    import json

    print(json.dumps(list_profiles(), ensure_ascii=False, indent=2))
    print("情感韵律示例:")
    for e in ("neutral", "happy", "sad", "angry", "whisper"):
        print(f"  {e:8s} -> {resolve_prosody(get_profile('jarvis'), e)}")
