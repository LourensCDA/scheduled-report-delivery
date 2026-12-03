"""ISO report weeks, Monday 00:00 to the next Monday 00:00 in South African time."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone

# South Africa has kept UTC+2 all year since 1944, so a fixed offset is exact and avoids
# needing the tz database, which Windows Python does not ship with.
SAST = timezone(timedelta(hours=2), "SAST")

_WEEK_PATTERN = re.compile(r"(\d{4})-W(\d{2})")


class WeekError(ValueError):
    """The text is not a valid ISO week, or the week does not exist."""


@dataclass(frozen=True, order=True)
class ReportWeek:
    """One ISO week (for example 2026-W48) and its boundaries in SAST."""

    year: int
    week: int

    @classmethod
    def parse(cls, text: str) -> ReportWeek:
        """Read `YYYY-Www`.

        Raises:
            WeekError: If the format is wrong or the year has no such week (W53 exists only in some years).
        """
        match = _WEEK_PATTERN.fullmatch(text)
        if not match:
            raise WeekError(f"{text!r} is not an ISO week like 2026-W48")
        year, week = int(match[1]), int(match[2])
        try:
            date.fromisocalendar(year, week, 1)
        except ValueError:
            raise WeekError(f"{year} has no week {week:02d}") from None
        return cls(year, week)

    @classmethod
    def containing(cls, moment: datetime) -> ReportWeek:
        """The week that `moment` (timezone-aware) falls in, judged by the SAST calendar."""
        year, week, _day = moment.astimezone(SAST).isocalendar()
        return cls(year, week)

    @classmethod
    def last_completed(cls, now: datetime) -> ReportWeek:
        """The most recent week that has fully ended at `now`; the default for a scheduled run."""
        return cls.containing(now - timedelta(days=7))

    @property
    def label(self) -> str:
        return f"{self.year}-W{self.week:02d}"

    @property
    def start(self) -> datetime:
        """Monday 00:00 SAST (inclusive)."""
        return datetime.combine(date.fromisocalendar(self.year, self.week, 1), time(0), SAST)

    @property
    def end(self) -> datetime:
        """The next Monday 00:00 SAST (exclusive)."""
        return self.start + timedelta(days=7)

    def has_ended(self, now: datetime) -> bool:
        return now >= self.end

    def utc_bounds(self) -> tuple[str, str]:
        """Start and end as the UTC text the database stores, for half-open `>= start AND < end` queries."""
        return to_utc_text(self.start), to_utc_text(self.end)

    def __str__(self) -> str:
        return self.label


def to_utc_text(moment: datetime) -> str:
    """Format an aware datetime as `YYYY-MM-DDTHH:MM:SSZ`, the only timestamp format stored."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def from_utc_text(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
