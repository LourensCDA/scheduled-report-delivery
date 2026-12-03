"""SQL queries that collect one week's figures."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime

from weekly_report.weeks import SAST, ReportWeek, from_utc_text


@dataclass(frozen=True)
class EventRow:
    starts: datetime  # SAST
    title: str
    capacity: int
    attended: int


@dataclass(frozen=True)
class StockRow:
    code: str
    name: str
    opening: int
    received: int
    issued: int
    closing: int
    reorder_level: int

    @property
    def low(self) -> bool:
        return self.closing <= self.reorder_level


@dataclass(frozen=True)
class ReportData:
    """Everything the workbook shows for one week."""

    week: ReportWeek
    events: tuple[EventRow, ...]
    different_members: int
    stock: tuple[StockRow, ...]

    @property
    def attendances(self) -> int:
        return sum(e.attended for e in self.events)

    @property
    def received(self) -> int:
        return sum(s.received for s in self.stock)

    @property
    def issued(self) -> int:
        return sum(s.issued for s in self.stock)

    @property
    def low_stock(self) -> int:
        return sum(1 for s in self.stock if s.low)

    def fingerprint(self) -> str:
        """SHA-256 of the figures, used to notice that source data changed after the report was made."""
        payload = json.dumps(asdict(self), default=str, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def collect(conn: sqlite3.Connection, week: ReportWeek) -> ReportData:
    """Read the week's events, attendance and stock movements (Monday 00:00 to Monday 00:00 SAST)."""
    start, end = week.utc_bounds()
    events = tuple(
        EventRow(from_utc_text(starts_at).astimezone(SAST), title, capacity, attended)
        for starts_at, title, capacity, attended in conn.execute(
            """SELECT e.starts_at, e.title, e.capacity, COUNT(a.member_code)
               FROM event e LEFT JOIN attendance a ON a.event_id = e.id
               WHERE e.starts_at >= :start AND e.starts_at < :end
               GROUP BY e.id
               ORDER BY e.starts_at, e.id""",
            {"start": start, "end": end},
        )
    )
    (different_members,) = conn.execute(
        """SELECT COUNT(DISTINCT a.member_code)
           FROM attendance a JOIN event e ON e.id = a.event_id
           WHERE e.starts_at >= :start AND e.starts_at < :end""",
        {"start": start, "end": end},
    ).fetchone()
    # Quantities are not stored: each item's balance is the sum of its movements up to a moment,
    # so a past week reports the same figures whenever it is run.
    stock = tuple(
        StockRow(code, name, opening, received, issued, opening + received - issued, reorder_level)
        for code, name, reorder_level, opening, received, issued in conn.execute(
            """SELECT i.code, i.name, i.reorder_level,
                      COALESCE(SUM(CASE WHEN m.moved_at < :start THEN m.change END), 0),
                      COALESCE(SUM(CASE WHEN m.moved_at >= :start AND m.change > 0 THEN m.change END), 0),
                      COALESCE(SUM(CASE WHEN m.moved_at >= :start AND m.change < 0 THEN -m.change END), 0)
               FROM stock_item i JOIN stock_movement m ON m.item_code = i.code AND m.moved_at < :end
               GROUP BY i.code
               ORDER BY i.code""",
            {"start": start, "end": end},
        )
    )
    return ReportData(week, events, different_members, stock)
