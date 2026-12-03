from datetime import UTC, datetime

import pytest

from weekly_report.weeks import ReportWeek, WeekError


def utc(*args):
    return datetime(*args, tzinfo=UTC)


def test_week_runs_monday_to_monday_in_sast():
    week = ReportWeek.parse("2026-W48")
    assert week.utc_bounds() == ("2026-11-22T22:00:00Z", "2026-11-29T22:00:00Z")


@pytest.mark.parametrize(
    ("text", "start_utc"),
    [
        ("2026-W53", "2026-12-27T22:00:00Z"),  # 2026 has 53 weeks; W53 ends on Sun 3 Jan 2027
        ("2027-W01", "2027-01-03T22:00:00Z"),
        ("2025-W01", "2024-12-29T22:00:00Z"),  # week 1 of 2025 starts in December 2024
        ("2020-W53", "2020-12-27T22:00:00Z"),
    ],
)
def test_new_year_weeks(text, start_utc):
    assert ReportWeek.parse(text).utc_bounds()[0] == start_utc


@pytest.mark.parametrize("text", ["2025-W53", "2026-W00", "2026-W54", "2026-48", "2026-W8", " 2026-W48", "x"])
def test_bad_weeks_are_refused(text):
    with pytest.raises(WeekError):
        ReportWeek.parse(text)


@pytest.mark.parametrize(
    ("moment", "week"),
    [
        (utc(2026, 11, 29, 21, 59, 59), "2026-W48"),  # Sun 23:59:59 SAST
        (utc(2026, 11, 29, 22, 0, 0), "2026-W49"),  # Mon 00:00 SAST, still Sunday in UTC
        (utc(2027, 1, 3, 21, 59, 59), "2026-W53"),  # Sun 3 Jan 2027 belongs to 2026's last week
        (utc(2027, 1, 3, 22, 0, 0), "2027-W01"),
        (utc(2024, 12, 29, 22, 30, 0), "2025-W01"),  # Mon 30 Dec 2024 SAST
    ],
)
def test_week_containing_uses_the_sast_calendar(moment, week):
    assert ReportWeek.containing(moment).label == week


@pytest.mark.parametrize(
    ("now", "week"),
    [
        (utc(2027, 1, 3, 21, 59), "2026-W52"),  # Sunday night SAST: W53 is not over yet
        (utc(2027, 1, 3, 22, 0), "2026-W53"),  # Monday 00:00 SAST: W53 has just ended
        (utc(2026, 12, 3, 10, 0), "2026-W48"),
    ],
)
def test_last_completed_week(now, week):
    assert ReportWeek.last_completed(now).label == week


def test_has_ended_at_monday_midnight_sast():
    week = ReportWeek.parse("2026-W48")
    assert not week.has_ended(utc(2026, 11, 29, 21, 59, 59))
    assert week.has_ended(utc(2026, 11, 29, 22, 0, 0))
