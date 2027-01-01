"""编码日志：码表校验、Markdown 定义文、重复合并、还原与压缩统计。"""

from __future__ import annotations

import datetime as dt

import pytest

from butler.core.log_codec import (
    ACTIONS,
    RESULTS,
    append,
    day_path,
    decode,
    encode,
    iter_entries,
    main,
    parse_line,
    record,
    render,
    stats,
)

WHEN = dt.datetime(2027, 1, 1, 14, 32, 5)


def test_encode_uses_short_codes():
    assert encode("WR", "OK", "api.py", when=WHEN) == "- 14:32:05 WR.OK api.py"


def test_unknown_codes_are_rejected():
    with pytest.raises(ValueError):
        encode("ZZ", "OK")
    with pytest.raises(ValueError):
        encode("WR", "MAYBE")


def test_parse_line_roundtrip():
    entry = parse_line("- 14:32:07 EX.OK ×12 pytest")

    assert entry is not None
    assert (entry.action, entry.result, entry.count, entry.target) == ("EX", "OK", 12, "pytest")
    assert entry.to_line() == "- 14:32:07 EX.OK ×12 pytest"


def test_parse_line_ignores_header_and_legend():
    assert parse_line("# 编码日志 2027-01-01") is None
    assert parse_line("<!-- 定义文 v1 -->") is None
    assert decode("# 编码日志 2027-01-01") == "# 编码日志 2027-01-01"


def test_decode_restores_chinese():
    assert decode("- 14:32:05 WR.OK api.py") == "14:32:05 写入成功：api.py"
    assert decode("- 14:33:01 EX.ER deploy.sh exit=1") == "14:33:01 执行失败：deploy.sh exit=1"
    assert decode("- 14:32:07 EX.OK ×12 pytest") == "14:32:07 执行成功（重复 12 次）：pytest"


def test_append_creates_markdown_with_legend(tmp_path):
    result = append("WR", "OK", "api.py", path=tmp_path, when=WHEN)

    file_path = day_path(WHEN.date(), tmp_path)
    text = file_path.read_text(encoding="utf-8")
    assert text.startswith("# 编码日志 2027-01-01")
    assert "定义文 v1" in text
    assert "- 14:32:05 WR.OK api.py" in text
    assert result["merged"] is False


def test_repeated_events_merge_into_count(tmp_path):
    append("EX", "OK", "pytest", path=tmp_path, when=WHEN)
    append("EX", "OK", "pytest", path=tmp_path, when=WHEN + dt.timedelta(seconds=3))
    merged = append("EX", "OK", "pytest", path=tmp_path, when=WHEN + dt.timedelta(seconds=9))

    entries = iter_entries(day_path(WHEN.date(), tmp_path))
    assert merged["merged"] is True
    assert merged["count"] == 3
    assert len(entries) == 1, "同一分钟的重复事件应合并成一条"
    assert entries[0].count == 3

    append("EX", "ER", "deploy.sh", path=tmp_path, when=WHEN + dt.timedelta(seconds=20))
    assert len(iter_entries(day_path(WHEN.date(), tmp_path))) == 2


def test_render_returns_readable_markdown(tmp_path):
    append("RD", "OK", "config.yaml", path=tmp_path, when=WHEN)
    append("WR", "ER", "cache.db", path=tmp_path, when=WHEN + dt.timedelta(minutes=1))

    output = render(day_path(WHEN.date(), tmp_path))

    assert output.startswith("# 编码日志还原 2027-01-01")
    assert "读取成功：config.yaml" in output
    assert "写入失败：cache.db" in output
    assert "定义文" not in output


def test_stats_reports_saving(tmp_path):
    for minute in range(5):
        append("EX", "OK", "pytest", path=tmp_path, when=WHEN + dt.timedelta(minutes=minute))

    result = stats(day_path(WHEN.date(), tmp_path))

    assert result["lines"] == 5
    assert result["events"] == 5
    assert result["by_action"] == {"EX": 5}
    assert result["by_result"] == {"OK": 5}
    assert result["ratio"] > 1, "还原成中文后应比存储的编码更长"


def test_codebook_is_two_way_readable():
    assert all(len(code) == 2 and zh for code, zh in ACTIONS.items())
    assert all(len(code) == 2 and zh for code, zh in RESULTS.items())


def test_cli_render_and_stats(tmp_path, capsys):
    append("WR", "OK", "api.py", path=tmp_path, when=WHEN)
    target = day_path(WHEN.date(), tmp_path)

    assert main(["render", str(target)]) == 0
    assert "写入成功：api.py" in capsys.readouterr().out

    assert main(["stats", str(target)]) == 0
    assert "体积比" in capsys.readouterr().out

    assert main(["codebook"]) == 0
    assert "WR=写入" in capsys.readouterr().out


def test_record_never_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("BUTLER_CODED_LOG_DIR", str(tmp_path))

    record("TS", "OK", "做个助手")
    record("ZZ", "OK", "坏码")  # 码表里没有的动作不该把业务搞崩

    text = (tmp_path / f"{dt.date.today().isoformat()}.md").read_text(encoding="utf-8")
    assert "TS.OK 做个助手" in text
