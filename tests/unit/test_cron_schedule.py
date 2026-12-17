"""计划模型测试：日历规则、五段 Cron、时区与参数校验。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from butler.core.cron.schedule import (
    CRON,
    DAILY,
    EVERY_MINUTES,
    MONTHLY,
    ONCE,
    WEEKDAYS,
    WEEKLY,
    CronExpr,
    Schedule,
    ScheduleError,
    parse_schedule,
)

SH = ZoneInfo("Asia/Shanghai")


def at(y, m, d, hh=0, mm=0, tz=SH):
    return datetime(y, m, d, hh, mm, tzinfo=tz)


# --------------------------------------------------------------------------- #
# 日历规则
# --------------------------------------------------------------------------- #


def test_daily_before_and_after_the_time():
    plan = Schedule.from_dict({"kind": DAILY, "at": "09:00"})
    assert plan.next_after(at(2026, 12, 17, 8, 0)) == at(2026, 12, 17, 9, 0)
    assert plan.next_after(at(2026, 12, 17, 9, 0)) == at(2026, 12, 18, 9, 0)
    assert plan.next_after(at(2026, 12, 17, 9, 0), inclusive=True) == at(2026, 12, 17, 9, 0)


def test_weekdays_skips_weekend():
    plan = Schedule.from_dict({"kind": WEEKDAYS, "at": "09:00"})
    friday = at(2026, 12, 18, 10, 0)  # 周五 10:00
    assert plan.next_after(friday) == at(2026, 12, 21, 9, 0)  # 周一 09:00


def test_weekly_only_selected_days():
    plan = Schedule.from_dict({"kind": WEEKLY, "weekdays": [0, 2], "at": "18:30"})
    # 2026-12-17 是周四 → 下一个周一
    assert plan.next_after(at(2026, 12, 17, 12, 0)) == at(2026, 12, 21, 18, 30)
    # 周一 19:00 之后 → 周三
    assert plan.next_after(at(2026, 12, 21, 19, 0)) == at(2026, 12, 23, 18, 30)


def test_monthly_rolls_into_next_month():
    plan = Schedule.from_dict({"kind": MONTHLY, "day": 1, "at": "08:00"})
    assert plan.next_after(at(2026, 12, 17, 12, 0)) == at(2027, 1, 1, 8, 0)


def test_monthly_skips_months_without_that_day():
    plan = Schedule.from_dict({"kind": MONTHLY, "day": 31, "at": "08:00"})
    # 1 月 31 日之后，2 月没有 31 日 → 3 月 31 日
    assert plan.next_after(at(2027, 1, 31, 9, 0)) == at(2027, 3, 31, 8, 0)


def test_once_is_terminal():
    plan = Schedule.from_dict({"kind": ONCE, "at": "2026-12-18 09:00"})
    assert plan.next_after(at(2026, 12, 17, 12, 0)) == at(2026, 12, 18, 9, 0)
    assert plan.next_after(at(2026, 12, 18, 10, 0)) is None


def test_interval_kinds_add_from_now():
    plan = Schedule.from_dict({"kind": EVERY_MINUTES, "minutes": 30})
    now = at(2026, 12, 17, 12, 0)
    assert plan.next_after(now) == now + timedelta(minutes=30)


# --------------------------------------------------------------------------- #
# Cron
# --------------------------------------------------------------------------- #


def test_cron_workday_morning():
    plan = Schedule.from_dict({"kind": CRON, "expr": "0 9 * * 1-5"})
    assert plan.next_after(at(2026, 12, 18, 10, 0)) == at(2026, 12, 21, 9, 0)


def test_cron_step_minutes():
    plan = Schedule.from_dict({"kind": CRON, "expr": "*/15 * * * *"})
    assert plan.next_after(at(2026, 12, 17, 9, 2)) == at(2026, 12, 17, 9, 15)
    assert plan.next_after(at(2026, 12, 17, 9, 15)) == at(2026, 12, 17, 9, 30)


def test_cron_sunday_accepts_zero_and_seven():
    sunday_zero = CronExpr.parse("0 9 * * 0")
    sunday_seven = CronExpr.parse("0 9 * * 7")
    assert sunday_zero.weekdays == sunday_seven.weekdays == frozenset({0})


def test_cron_day_or_weekday_rule():
    # 每月 1 日或每周日 09:00
    plan = Schedule.from_dict({"kind": CRON, "expr": "0 9 1 * 0"})
    # 2026-12-17 是周四 → 最近的周日 12-20
    assert plan.next_after(at(2026, 12, 17, 12, 0)) == at(2026, 12, 20, 9, 0)


def test_cron_lists_and_ranges():
    expr = CronExpr.parse("5,35 8-10 * 1,6 *")
    assert expr.minutes == frozenset({5, 35})
    assert expr.hours == frozenset({8, 9, 10})
    assert expr.months == frozenset({1, 6})


@pytest.mark.parametrize(
    "expr, code",
    [
        ("0 9 * *", "cron_field_count"),
        ("60 9 * * *", "cron_out_of_range"),
        ("0 24 * * *", "cron_out_of_range"),
        ("0 9 0 * *", "cron_out_of_range"),
        ("0 9 * 13 *", "cron_out_of_range"),
        ("*/0 9 * * *", "cron_bad_step"),
        ("a 9 * * *", "cron_bad_field"),
    ],
)
def test_cron_rejects_bad_expressions(expr, code):
    with pytest.raises(ScheduleError) as info:
        CronExpr.parse(expr)
    assert info.value.code == code


# --------------------------------------------------------------------------- #
# 时区
# --------------------------------------------------------------------------- #


def test_schedule_respects_its_own_timezone():
    plan = Schedule.from_dict(
        {"kind": DAILY, "at": "09:00", "timezone": "America/New_York"}
    )
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    nxt = plan.next_after(now)
    assert nxt.astimezone(ZoneInfo("America/New_York")).hour == 9
    assert nxt == datetime(2026, 12, 17, 14, 0, tzinfo=timezone.utc)


def test_dst_transition_keeps_wall_clock_hour():
    plan = Schedule.from_dict(
        {"kind": DAILY, "at": "09:00", "timezone": "America/New_York"}
    )
    # 2027-03-14 美国进入夏令时
    before = datetime(2027, 3, 13, 12, 0, tzinfo=ZoneInfo("America/New_York"))
    nxt = plan.next_after(before)
    assert nxt.hour == 9
    assert nxt.utcoffset() == timedelta(hours=-4)  # EDT


def test_unknown_timezone_fails_fast():
    with pytest.raises(ScheduleError) as info:
        Schedule.from_dict({"kind": DAILY, "at": "09:00", "timezone": "Mars/Olympus"})
    assert info.value.code == "bad_timezone"


# --------------------------------------------------------------------------- #
# 校验与往返
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "payload, code",
    [
        ({"kind": "hourly"}, "bad_kind"),
        ({"kind": DAILY, "at": "25:00"}, "bad_time"),
        ({"kind": DAILY, "at": "9"}, "bad_time"),
        ({"kind": WEEKLY, "at": "09:00"}, "bad_weekdays"),
        ({"kind": WEEKLY, "at": "09:00", "weekdays": [7]}, "bad_weekdays"),
        ({"kind": MONTHLY, "at": "09:00", "day": 32}, "bad_day"),
        ({"kind": ONCE}, "bad_once_time"),
        ({"kind": EVERY_MINUTES, "minutes": 0}, "bad_interval"),
        ({"kind": CRON}, "bad_cron"),
    ],
)
def test_invalid_schedules_have_actionable_codes(payload, code):
    with pytest.raises(ScheduleError) as info:
        parse_schedule(payload)
    assert info.value.code == code


def test_round_trip_to_dict():
    for payload in (
        {"kind": DAILY, "at": "09:15", "timezone": "Asia/Shanghai"},
        {"kind": WEEKLY, "weekdays": [1, 3], "at": "18:30"},
        {"kind": MONTHLY, "day": 5, "at": "07:00"},
        {"kind": CRON, "expr": "0 9 * * 1-5"},
        {"kind": ONCE, "at": "2026-12-18 09:00"},
        {"kind": "every_hours", "hours": 2},
    ):
        plan = Schedule.from_dict(payload)
        restored = Schedule.from_dict(plan.to_dict())
        assert restored.to_dict() == plan.to_dict()
        assert restored.next_after(at(2026, 12, 17, 12, 0)) == plan.next_after(
            at(2026, 12, 17, 12, 0)
        )


def test_describe_is_human_readable():
    assert "09:00" in Schedule.from_dict({"kind": DAILY, "at": "09:00"}).describe()
    assert "工作日" in Schedule.from_dict({"kind": WEEKDAYS, "at": "09:00"}).describe()
    assert "周三" in Schedule.from_dict(
        {"kind": WEEKLY, "weekdays": [2], "at": "18:30"}
    ).describe()
    assert "每月 1 日" in Schedule.from_dict(
        {"kind": MONTHLY, "day": 1, "at": "08:00"}
    ).describe()
    assert "0 9 * * 1-5" in Schedule.from_dict(
        {"kind": CRON, "expr": "0 9 * * 1-5"}
    ).describe()
    assert "一次" in Schedule.from_dict(
        {"kind": ONCE, "at": "2026-12-18 09:00"}
    ).describe()


def test_occurrences_between_counts_missed_periods():
    plan = Schedule.from_dict({"kind": EVERY_MINUTES, "minutes": 30})
    start = at(2026, 12, 17, 9, 0)
    end = at(2026, 12, 17, 11, 0)
    assert len(plan.occurrences_between(start, end)) == 4
