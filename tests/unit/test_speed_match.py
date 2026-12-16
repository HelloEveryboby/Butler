"""语速跟随：测量、限幅、TTS 参数换算。"""

from __future__ import annotations

from butler.core.voice.speed_match import (
    MAX_SPEED,
    MIN_SPEED,
    count_units,
    match,
    measure,
    speed_for,
    tts_kwargs,
)


def test_count_units_mixed():
    chars, words = count_units("把这个 GitHub 仓库接起来")
    assert chars == 8
    assert words == 1


def test_measure_chinese_baseline():
    # 12 字 / 3 秒 = 240 字/分，正好是基准
    reading = measure("把这段对话的语速跟上来吧", 3.0)
    assert reading is not None
    assert reading.unit == "cpm"
    assert 200 < reading.value < 280


def test_measure_english():
    reading = measure("let us talk about the memory system now", 4.0)
    assert reading is not None
    assert reading.unit == "wpm"
    assert reading.value > 0


def test_measure_guards():
    assert measure("", 3.0) is None
    assert measure("你好", 0) is None
    assert measure("你好", -1) is None
    assert measure("!!!", 2.0) is None


def test_speed_matches_reference():
    reading = measure("把这段对话的语速跟上来吧", 3.0)
    result = speed_for(reading)
    assert 0.9 <= result.speed <= 1.1


def test_speed_clamped_and_quantized():
    fast = measure("字" * 400, 10.0)      # 2400 字/分，离谱
    slow = measure("字" * 20, 60.0)       # 20 字/分，也离谱
    assert speed_for(fast).speed == MAX_SPEED
    assert speed_for(slow).speed == MIN_SPEED
    assert speed_for(fast).clamped is True
    mid = measure("字" * 264, 60.0)       # 264 字/分 ≈ 1.1
    assert abs(speed_for(mid).speed * 20 - round(speed_for(mid).speed * 20)) < 1e-9


def test_match_none_and_summary():
    assert match("", 1.0) is None
    result = match("把这段对话的语速跟上来吧", 3.0)
    assert result is not None
    assert "字/分" in result.summary()


def test_tts_kwargs_shapes():
    text = "把这段对话的语速跟上来吧"
    assert tts_kwargs("", 1.0) == {}
    generic = tts_kwargs(text, 3.0)
    assert "speed" in generic
    azure = tts_kwargs(text, 3.0, engine="azure")
    assert azure["rate"].endswith("%")
    assert azure["rate"].startswith(("+", "-", "0"))
