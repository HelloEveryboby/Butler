"""定时计划模型 — 把"什么时候跑"从固定秒数升级成日历规则。

旧实现 ``butler/core/cron_scheduler.py`` 只有 ``add_task(interval_seconds=...)``：
能表达"每 30 分钟"，表达不了"每个工作日 09:00"、"每月 1 号 08:00"、
"北京时间明天上午 9 点一次"。这里补上完整的计划语义：

    once            一次（带日期、时间、时区）
    every_minutes   每 N 分钟
    every_hours     每 N 小时
    daily           每天 HH:MM
    weekdays        工作日（周一至周五）HH:MM
    weekly          指定星期几 HH:MM
    monthly         每月 N 日 HH:MM
    cron            自定义五段 Cron（分 时 日 月 星期）

所有计算都在任务保存的时区里做（默认 ``Asia/Shanghai``），跨夏令时不会漂移：
候选时间先按本地时区落地，再取绝对时刻。
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ONCE = "once"
EVERY_MINUTES = "every_minutes"
EVERY_HOURS = "every_hours"
DAILY = "daily"
WEEKDAYS = "weekdays"
WEEKLY = "weekly"
MONTHLY = "monthly"
CRON = "cron"

KINDS = (ONCE, EVERY_MINUTES, EVERY_HOURS, DAILY, WEEKDAYS, WEEKLY, MONTHLY, CRON)
TIME_BASED = (DAILY, WEEKDAYS, WEEKLY, MONTHLY)
INTERVAL_BASED = (EVERY_MINUTES, EVERY_HOURS)

DEFAULT_TIMEZONE = "Asia/Shanghai"
_WEEKDAY_NAMES = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
# 搜索未来触发点的上限：一次性任务可能排到很久以后，四年的日历扫描足够覆盖
# 每月/每年级别的规则（含 2 月 29 日这种四年一遇的边界）。
_MAX_SCAN_DAYS = 366 * 4 + 1


class ScheduleError(ValueError):
    """计划参数不合法。``code`` 供工具层直接回给模型，便于自我修正。"""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.details = details

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"error": str(self), "code": self.code}
        payload.update(self.details)
        return payload


# --------------------------------------------------------------------------- #
# 五段 Cron
# --------------------------------------------------------------------------- #


def _expand_field(
    raw: str,
    *,
    name: str,
    low: int,
    high: int,
    allow_7_as_sunday: bool = False,
) -> set[int]:
    """展开一个 Cron 字段：``*``、``*/n``、``a-b``、``a-b/n``、``a,b``。"""
    text = raw.strip()
    if not text:
        raise ScheduleError("cron_empty_field", f"Cron 的{name}字段为空")

    values: set[int] = set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            raise ScheduleError("cron_bad_field", f"Cron 的{name}字段有空白项：{raw!r}")

        step = 1
        if "/" in part:
            part, _, step_text = part.partition("/")
            if not step_text.isdigit() or int(step_text) <= 0:
                raise ScheduleError(
                    "cron_bad_step", f"Cron 的{name}字段步长非法：{raw!r}"
                )
            step = int(step_text)

        if part == "*":
            start, end = low, high
        elif "-" in part:
            lo_text, _, hi_text = part.partition("-")
            if not lo_text.isdigit() or not hi_text.isdigit():
                raise ScheduleError(
                    "cron_bad_range", f"Cron 的{name}字段区间非法：{raw!r}"
                )
            start, end = int(lo_text), int(hi_text)
        elif part.isdigit():
            start = end = int(part)
            if step != 1:
                # ``5/15`` 在部分实现里表示"从 5 开始每 15"，这里按标准语义展开到上界
                end = high
        else:
            raise ScheduleError("cron_bad_field", f"Cron 的{name}字段无法解析：{raw!r}")

        if allow_7_as_sunday and end == 7:
            end = 7
        if start < low or end > high or start > end:
            raise ScheduleError(
                "cron_out_of_range",
                f"Cron 的{name}字段超出范围 {low}-{high}：{raw!r}",
                field=name,
                low=low,
                high=high,
            )
        values.update(range(start, end + 1, step))

    if not values:
        raise ScheduleError("cron_empty_field", f"Cron 的{name}字段没有匹配值：{raw!r}")
    return values


@dataclass(frozen=True)
class CronExpr:
    """标准五段 Cron：``分 时 日 月 星期``。

    星期用 0/7 表示周日、1-6 表示周一至周六。日与星期同时受限时按 Vixie cron
    的规则取"或"关系（任一命中即触发），这是绝大多数 Linux 发行版的行为。
    """

    expr: str
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]  # 0=周日 … 6=周六
    day_restricted: bool
    weekday_restricted: bool

    @classmethod
    def parse(cls, expr: str) -> CronExpr:
        fields = str(expr).split()
        if len(fields) != 5:
            raise ScheduleError(
                "cron_field_count",
                "Cron 需要五段（分 时 日 月 星期），例如 0 9 * * 1-5",
                got=len(fields),
            )
        minutes = _expand_field(fields[0], name="分", low=0, high=59)
        hours = _expand_field(fields[1], name="时", low=0, high=23)
        days = _expand_field(fields[2], name="日", low=1, high=31)
        months = _expand_field(fields[3], name="月", low=1, high=12)
        raw_weekdays = _expand_field(
            fields[4], name="星期", low=0, high=7, allow_7_as_sunday=True
        )
        weekdays = {0 if d == 7 else d for d in raw_weekdays}
        return cls(
            expr=" ".join(fields),
            minutes=frozenset(minutes),
            hours=frozenset(hours),
            days=frozenset(days),
            months=frozenset(months),
            weekdays=frozenset(weekdays),
            day_restricted=fields[2].strip() != "*",
            weekday_restricted=fields[4].strip() != "*",
        )

    def matches_day(self, day: date) -> bool:
        if day.month not in self.months:
            return False
        dom_ok = day.day in self.days
        # Python: 周一=0 … 周日=6；Cron: 周日=0
        dow = day.isoweekday() % 7
        dow_ok = dow in self.weekdays
        if self.day_restricted and self.weekday_restricted:
            return dom_ok or dow_ok
        if self.day_restricted:
            return dom_ok
        if self.weekday_restricted:
            return dow_ok
        return True


# --------------------------------------------------------------------------- #
# 计划
# --------------------------------------------------------------------------- #


def _parse_hhmm(value: str) -> tuple[int, int]:
    text = str(value).strip()
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", text)
    if not match:
        raise ScheduleError("bad_time", f"时间要写成 HH:MM，例如 09:00，收到 {value!r}")
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ScheduleError("bad_time", f"时间超出范围：{value!r}")
    return hour, minute


def _coerce_timezone(name: str | None) -> ZoneInfo:
    tz_name = (name or DEFAULT_TIMEZONE).strip() or DEFAULT_TIMEZONE
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ScheduleError(
            "bad_timezone", f"未知时区：{tz_name}（应形如 Asia/Shanghai）"
        ) from exc


def ensure_aware(value: datetime, tz: ZoneInfo) -> datetime:
    """把 naive 时间按任务时区落地；aware 时间原样返回。"""
    if value.tzinfo is None:
        return value.replace(tzinfo=tz)
    return value


@dataclass(frozen=True)
class Schedule:
    kind: str
    timezone: str = DEFAULT_TIMEZONE
    at_hour: int | None = None
    at_minute: int | None = None
    interval: int | None = None
    weekdays: tuple[int, ...] = ()
    day_of_month: int | None = None
    once_at: datetime | None = None
    cron: CronExpr | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    # -- 构造 ------------------------------------------------------------- #

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> Schedule:
        if not isinstance(payload, dict):
            raise ScheduleError("bad_schedule", "计划必须是对象")
        kind = str(payload.get("kind", "")).strip()
        if kind not in KINDS:
            raise ScheduleError(
                "bad_kind",
                f"未知的重复方式：{kind!r}",
                allowed=list(KINDS),
            )
        tz_name = str(payload.get("timezone") or DEFAULT_TIMEZONE)
        tz = _coerce_timezone(tz_name)

        if kind == ONCE:
            raw_at = payload.get("at")
            if isinstance(raw_at, datetime):
                once_at = ensure_aware(raw_at, tz)
            elif isinstance(raw_at, str) and raw_at.strip():
                try:
                    once_at = ensure_aware(datetime.fromisoformat(raw_at.strip()), tz)
                except ValueError as exc:
                    raise ScheduleError(
                        "bad_once_time",
                        "一次性任务的时间要写成 2026-12-18 09:00 或 ISO8601",
                        got=raw_at,
                    ) from exc
            else:
                raise ScheduleError("bad_once_time", "一次性任务需要 at（日期+时间）")
            return cls(kind=kind, timezone=tz_name, once_at=once_at)

        if kind in INTERVAL_BASED:
            key = "minutes" if kind == EVERY_MINUTES else "hours"
            raw = payload.get(key, payload.get("interval"))
            try:
                interval = int(raw)
            except (TypeError, ValueError) as exc:
                raise ScheduleError("bad_interval", f"每 N {key} 需要正整数 N") from exc
            if interval <= 0:
                raise ScheduleError("bad_interval", "间隔必须大于 0")
            return cls(kind=kind, timezone=tz_name, interval=interval)

        if kind == CRON:
            expr = payload.get("expr") or payload.get("cron")
            if not expr:
                raise ScheduleError("bad_cron", "自定义 Cron 需要 expr")
            return cls(kind=kind, timezone=tz_name, cron=CronExpr.parse(str(expr)))

        # 日历型：daily / weekdays / weekly / monthly
        hour, minute = _parse_hhmm(payload.get("at") or payload.get("time") or "")
        weekdays: tuple[int, ...] = ()
        day_of_month: int | None = None
        if kind == WEEKLY:
            raw_days = payload.get("weekdays")
            if raw_days is None:
                raise ScheduleError("bad_weekdays", "每周任务需要 weekdays，例如 [0, 2]")
            if isinstance(raw_days, (int, str)):
                raw_days = [raw_days]
            try:
                weekdays = tuple(sorted({int(d) for d in raw_days}))  # type: ignore[union-attr]
            except (TypeError, ValueError) as exc:
                raise ScheduleError("bad_weekdays", "weekdays 只接受 0-6 的整数") from exc
            if not weekdays or any(d < 0 or d > 6 for d in weekdays):
                raise ScheduleError("bad_weekdays", "weekdays 只接受 0-6 的整数")
        if kind == MONTHLY:
            try:
                day_of_month = int(payload.get("day", 1))
            except (TypeError, ValueError) as exc:
                raise ScheduleError("bad_day", "每月任务需要 day（1-31）") from exc
            if not 1 <= day_of_month <= 31:
                raise ScheduleError("bad_day", "day 必须在 1-31 之间")
        return cls(
            kind=kind,
            timezone=tz_name,
            at_hour=hour,
            at_minute=minute,
            weekdays=weekdays,
            day_of_month=day_of_month,
        )

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"kind": self.kind, "timezone": self.timezone}
        if self.kind == ONCE and self.once_at is not None:
            payload["at"] = self.once_at.isoformat()
        elif self.kind in INTERVAL_BASED:
            key = "minutes" if self.kind == EVERY_MINUTES else "hours"
            payload[key] = self.interval
        elif self.kind == CRON and self.cron is not None:
            payload["expr"] = self.cron.expr
        else:
            payload["at"] = f"{self.at_hour:02d}:{self.at_minute:02d}"
            if self.kind == WEEKLY:
                payload["weekdays"] = list(self.weekdays)
            if self.kind == MONTHLY:
                payload["day"] = self.day_of_month
        return payload

    # -- 计算 ------------------------------------------------------------- #

    @property
    def tz(self) -> ZoneInfo:
        return _coerce_timezone(self.timezone)

    def next_after(self, now: datetime, *, inclusive: bool = False) -> datetime | None:
        """返回严格晚于 ``now`` 的下一个触发时刻；不再触发时返回 ``None``。"""
        tz = self.tz
        anchor = ensure_aware(now, tz).astimezone(tz)

        if self.kind == ONCE:
            if self.once_at is None:
                return None
            target = self.once_at.astimezone(tz)
            if target > anchor or (inclusive and target == anchor):
                return target
            return None

        if self.kind in INTERVAL_BASED:
            delta = (
                timedelta(minutes=self.interval or 0)
                if self.kind == EVERY_MINUTES
                else timedelta(hours=self.interval or 0)
            )
            return anchor + delta

        if self.kind == CRON:
            return self._next_cron(anchor, inclusive=inclusive)

        return self._next_calendar(anchor, inclusive=inclusive)

    def _next_calendar(self, anchor: datetime, *, inclusive: bool) -> datetime | None:
        tz = self.tz
        at = time(self.at_hour or 0, self.at_minute or 0)
        start_day = anchor.date()
        for offset in range(_MAX_SCAN_DAYS):
            day = start_day + timedelta(days=offset)
            if self.kind == WEEKDAYS and day.weekday() >= 5:
                continue
            if self.kind == WEEKLY and day.weekday() not in self.weekdays:
                continue
            if self.kind == MONTHLY and day.day != self.day_of_month:
                continue
            candidate = datetime.combine(day, at, tzinfo=tz)
            if candidate > anchor or (inclusive and candidate == anchor):
                return candidate
        return None

    def _next_cron(self, anchor: datetime, *, inclusive: bool) -> datetime | None:
        if self.cron is None:
            return None
        tz = self.tz
        start_day = anchor.date()
        for offset in range(_MAX_SCAN_DAYS):
            day = start_day + timedelta(days=offset)
            if not self.cron.matches_day(day):
                continue
            for hour in sorted(self.cron.hours):
                for minute in sorted(self.cron.minutes):
                    candidate = datetime.combine(
                        day, time(hour, minute), tzinfo=tz
                    )
                    if candidate > anchor or (inclusive and candidate == anchor):
                        return candidate
        return None

    def occurrences_between(
        self, start: datetime, end: datetime, *, cap: int = 500
    ) -> list[datetime]:
        """列出 ``(start, end]`` 内的触发点，用于估算"错过了几次"。"""
        found: list[datetime] = []
        cursor = start
        while len(found) < cap:
            nxt = self.next_after(cursor)
            if nxt is None or nxt > end:
                break
            found.append(nxt)
            cursor = nxt
        return found

    # -- 描述 ------------------------------------------------------------- #

    def describe(self) -> str:
        tz = self.timezone
        if self.kind == ONCE:
            stamp = self.once_at.astimezone(self.tz).strftime("%Y-%m-%d %H:%M") if self.once_at else "未设置"
            return f"一次：{stamp}（{tz}）"
        if self.kind == EVERY_MINUTES:
            return f"每 {self.interval} 分钟"
        if self.kind == EVERY_HOURS:
            return f"每 {self.interval} 小时"
        if self.kind == CRON and self.cron is not None:
            return f"自定义 Cron：{self.cron.expr}（{tz}）"
        hhmm = f"{self.at_hour:02d}:{self.at_minute:02d}"
        if self.kind == DAILY:
            return f"每天 {hhmm}（{tz}）"
        if self.kind == WEEKDAYS:
            return f"工作日 {hhmm}（{tz}）"
        if self.kind == WEEKLY:
            names = "、".join(_WEEKDAY_NAMES[d] for d in self.weekdays)
            return f"每 {names} {hhmm}（{tz}）"
        if self.kind == MONTHLY:
            return f"每月 {self.day_of_month} 日 {hhmm}（{tz}）"
        return self.kind


def parse_schedule(payload: dict[str, Any] | Schedule) -> Schedule:
    if isinstance(payload, Schedule):
        return payload
    return Schedule.from_dict(payload)


def payload_from_args(args: dict[str, Any]) -> dict[str, Any]:
    """把「扁平参数」（工具/HTTP 的入参）拼成计划字典。

    工具层与 HTTP 层共用这一处，避免两套参数拼装各自漂移。
    """
    payload: dict[str, Any] = {
        "kind": str(args.get("kind") or "").strip(),
        "timezone": str(args.get("timezone") or DEFAULT_TIMEZONE),
    }
    kind = payload["kind"]
    if kind == ONCE:
        payload["at"] = args.get("at")
    elif kind == EVERY_MINUTES:
        payload["minutes"] = args.get("minutes", args.get("interval"))
    elif kind == EVERY_HOURS:
        payload["hours"] = args.get("hours", args.get("interval"))
    elif kind == CRON:
        payload["expr"] = args.get("expr")
    else:
        payload["at"] = args.get("at")
        if kind == WEEKLY:
            payload["weekdays"] = args.get("weekdays")
        if kind == MONTHLY:
            payload["day"] = args.get("day")
    return payload


def from_flat_args(args: dict[str, Any]) -> Schedule:
    return Schedule.from_dict(payload_from_args(args))


def next_run_from(
    schedule: Schedule, now: datetime | None = None
) -> datetime | None:
    now = now or datetime.now(timezone.utc)
    return schedule.next_after(now, inclusive=True)


def weekdays_from_cron(expr: str) -> Iterable[int]:
    """辅助：把 Cron 的星期字段摊平成 0-6（周日=0）。"""
    fields = str(expr).split()
    if len(fields) != 5:
        return ()
    values = _expand_field(fields[4], name="星期", low=0, high=7, allow_7_as_sunday=True)
    return sorted({0 if d == 7 else d for d in values})
