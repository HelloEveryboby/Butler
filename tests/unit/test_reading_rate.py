"""朗读语速：取值范围/步进量化、写回 config.yaml（保留注释）、朗读服务热调速。"""

from __future__ import annotations

import yaml

from butler.core.reading.rate import (
    MAX_RATE,
    MIN_RATE,
    RATE_STEP,
    format_rate,
    rate_from_ratio,
    rate_ratio,
    save_default_rate,
    snap_rate,
)


def test_release_constants():
    assert (MIN_RATE, MAX_RATE, RATE_STEP) == (0.5, 2.0, 0.005)


def test_snap_rate_clamps_and_quantizes_to_three_decimals():
    assert snap_rate(0.1) == MIN_RATE
    assert snap_rate(9) == MAX_RATE
    assert snap_rate(1.231) == 1.23
    assert snap_rate(1.233) == 1.235
    assert snap_rate(1.234) == 1.235
    assert snap_rate(1.235) == 1.235
    assert snap_rate(1.25) == 1.25
    assert snap_rate("1.005") == 1.005
    assert snap_rate(None) == 1.0
    assert snap_rate("不是数字") == 1.0
    # 任意取值都对齐到 0.005 步进的三位小数网格
    assert snap_rate(1.23456) == 1.235


def test_rate_ratio_roundtrip():
    assert rate_ratio(MIN_RATE) == 0.0
    assert rate_ratio(MAX_RATE) == 1.0
    assert rate_ratio(1.25) == 0.5
    assert rate_from_ratio(0.0) == MIN_RATE
    assert rate_from_ratio(1.0) == MAX_RATE
    for value in (0.5, 0.75, 1.0, 1.005, 1.15, 1.235, 1.5, 2.0):
        assert rate_from_ratio(rate_ratio(value)) == value


def test_format_rate():
    assert format_rate(1.0) == "1.0"
    assert format_rate(1.05) == "1.05"
    assert format_rate(1.235) == "1.235"
    assert format_rate(1.5) == "1.5"
    assert format_rate(2.0) == "2.0"


SAMPLE_CONFIG = """# Butler 配置文件
api:
  provider: "${AI_PROVIDER:-deepseek}"
  model_name: "${MODEL_NAME:-}"

# 小说朗读
reading:
  backend: "edge"
  default_rate: 1.0   # 语速倍率
  ai_analysis: false

# 文档扫描
scanner:
  default_mode: "color"
"""


def test_save_default_rate_only_touches_rate_line(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(SAMPLE_CONFIG, encoding="utf-8")

    value = save_default_rate(1.235, path=cfg)

    assert value == 1.235
    text = cfg.read_text(encoding="utf-8")
    # 注释、占位符、其它段都原样保留
    assert "# 语速倍率" in text
    assert 'provider: "${AI_PROVIDER:-deepseek}"' in text
    assert "default_rate: 1.235   # 语速倍率" in text
    data = yaml.safe_load(text)
    assert data["reading"]["default_rate"] == 1.235
    assert data["reading"]["backend"] == "edge"
    assert data["scanner"]["default_mode"] == "color"
    # 没有留下临时文件
    assert not list(tmp_path.glob(".*.tmp"))


def test_save_default_rate_inserts_line_when_missing(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("reading:\n  backend: edge\nscanner:\n  mode: color\n", encoding="utf-8")

    save_default_rate(0.85, path=cfg)

    data = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    assert data["reading"]["default_rate"] == 0.85
    assert data["reading"]["backend"] == "edge"
    assert data["scanner"]["mode"] == "color"


def test_save_default_rate_creates_section_when_absent(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("# 空配置\napi:\n  provider: deepseek\n", encoding="utf-8")

    save_default_rate(1.2, path=cfg)

    data = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    assert data["reading"]["default_rate"] == 1.2
    assert data["api"]["provider"] == "deepseek"
    assert cfg.read_text(encoding="utf-8").startswith("# 空配置\n")


def test_save_default_rate_clamps(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(SAMPLE_CONFIG, encoding="utf-8")
    assert save_default_rate(99, path=cfg) == 2.0
    assert yaml.safe_load(cfg.read_text(encoding="utf-8"))["reading"]["default_rate"] == 2.0


def test_reading_service_set_rate_updates_segments_in_place(tmp_path):
    """改语速要改在原来的 Segment 对象上：播放循环手里拿的是同一批对象。"""
    from butler.core.reading.reader import ReadingService

    service = ReadingService(db_path=tmp_path / "reading.db")
    text = "他低声说道：“慢一点。”\n\n“好的！”她大声回答。"
    service.open_text(text, name="测试")
    first_round = list(service.book["segments"])
    assert first_round
    old_rates = [segment.rate for segment in first_round]

    result = service.set_rate(1.5, persist=False)

    assert result == 1.5
    assert service.book["base_rate"] == 1.5
    assert service.status()["rate"] == 1.5
    # 同一批对象，原地改 rate
    assert list(service.book["segments"]) == first_round
    assert [id(s) for s in service.book["segments"]] == [id(s) for s in first_round]
    assert [s.rate for s in service.book["segments"]] != old_rates
    assert all(0.5 <= s.rate <= 2.0 for s in service.book["segments"])
    # 高声/低声的倍数关系还在：解析结果应反映新基准语速
    from butler.core.reading.script_parser import parse

    expected = [s.rate for s in parse(text, default_rate=1.5)]
    assert [s.rate for s in service.book["segments"]] == expected


def test_reading_service_open_uses_configured_rate(tmp_path, monkeypatch):
    from butler.core.reading import reader as reader_mod

    monkeypatch.setattr(reader_mod, "load_default_rate", lambda: 1.25)

    service = reader_mod.ReadingService(db_path=tmp_path / "reading.db")
    service.open_text("你好。世界。", name="测试")

    assert service.status()["rate"] == 1.25
    assert all(segment.rate == 1.25 for segment in service.book["segments"])


def test_native_tts_speak_applies_rate():
    from butler.core.voice_service import _native_tts_speak

    class FakeEngine:
        def __init__(self):
            self.props = {}
            self.said = []

        def setProperty(self, name, value):
            self.props[name] = value

        def say(self, text):
            self.said.append(text)

        def runAndWait(self):
            pass

    engine = FakeEngine()
    _native_tts_speak(engine, "你好", rate=1.5)
    assert engine.props["rate"] == 270  # 180 * 1.5
    _native_tts_speak(engine, "你好")
    assert engine.props["rate"] == 180
    _native_tts_speak(engine, "你好", rate=99)
    assert engine.props["rate"] == 360  # 夹到 2.0 倍
