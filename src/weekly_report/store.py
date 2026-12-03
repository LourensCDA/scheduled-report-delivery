"""SQLite storage: the made-up workshop data and the report run log."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

from weekly_report.weeks import to_utc_text

# Timestamps are UTC text in one fixed format, so text comparison orders them correctly.
_UTC_GLOB = "'[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]Z'"

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS event (
    id          INTEGER PRIMARY KEY,
    title       TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 120),
    starts_at   TEXT NOT NULL CHECK (starts_at GLOB {_UTC_GLOB}),
    capacity    INTEGER NOT NULL CHECK (capacity BETWEEN 1 AND 500)
) STRICT;

CREATE TABLE IF NOT EXISTS attendance (
    event_id    INTEGER NOT NULL REFERENCES event (id),
    member_code TEXT NOT NULL,
    PRIMARY KEY (event_id, member_code)
) STRICT;

CREATE TABLE IF NOT EXISTS stock_item (
    code          TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    reorder_level INTEGER NOT NULL CHECK (reorder_level >= 0)
) STRICT;

CREATE TABLE IF NOT EXISTS stock_movement (
    id          INTEGER PRIMARY KEY,
    item_code   TEXT NOT NULL REFERENCES stock_item (code),
    moved_at    TEXT NOT NULL CHECK (moved_at GLOB {_UTC_GLOB}),
    change      INTEGER NOT NULL CHECK (change <> 0)
) STRICT;

CREATE INDEX IF NOT EXISTS event_starts_at ON event (starts_at);
CREATE INDEX IF NOT EXISTS stock_movement_moved_at ON stock_movement (moved_at);

CREATE TABLE IF NOT EXISTS report_run (
    report_type      TEXT NOT NULL,
    iso_week         TEXT NOT NULL,
    template_version INTEGER NOT NULL,
    state            TEXT NOT NULL CHECK (state IN ('waiting', 'delivered')),
    checksum         TEXT NOT NULL,
    data_fingerprint TEXT NOT NULL,
    built_at         TEXT NOT NULL,
    delivered_at     TEXT,
    attempts         INTEGER NOT NULL DEFAULT 0,
    last_error       TEXT,
    PRIMARY KEY (report_type, iso_week, template_version),
    CHECK ((state = 'delivered') = (delivered_at IS NOT NULL))
) STRICT;
"""

WAITING = "waiting"
DELIVERED = "delivered"


@dataclass(frozen=True)
class ReportKey:
    """What identifies one report: its type, ISO week and template version."""

    report_type: str
    week: str
    template_version: int

    @property
    def file_name(self) -> str:
        return f"{self.report_type}_{self.week}_v{self.template_version}.xlsx"


@dataclass(frozen=True)
class RunRecord:
    """A row of the run log. No row means the report has not been made."""

    key: ReportKey
    state: str
    checksum: str
    data_fingerprint: str
    built_at: str
    delivered_at: str | None
    attempts: int
    last_error: str | None


def connect(path: Path | str) -> sqlite3.Connection:
    """Open (creating if needed) the database in autocommit mode, so each statement commits on its own."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None, timeout=10)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def has_source_data(conn: sqlite3.Connection) -> bool:
    return any(
        conn.execute(f"SELECT EXISTS (SELECT 1 FROM {table})").fetchone()[0]
        for table in ("event", "stock_item")
    )


def load_sample_data(conn: sqlite3.Connection) -> None:
    """Insert the bundled made-up workshop data in one transaction."""
    script = resources.files("weekly_report").joinpath("sample_data.sql").read_text(encoding="utf-8")
    conn.executescript("BEGIN;\n" + script + "\nCOMMIT;")


def get_run(conn: sqlite3.Connection, key: ReportKey) -> RunRecord | None:
    row = conn.execute(
        """SELECT state, checksum, data_fingerprint, built_at, delivered_at, attempts, last_error
           FROM report_run WHERE report_type = ? AND iso_week = ? AND template_version = ?""",
        (key.report_type, key.week, key.template_version),
    ).fetchone()
    return RunRecord(key, *row) if row else None


def list_runs(conn: sqlite3.Connection) -> list[RunRecord]:
    rows = conn.execute(
        """SELECT report_type, iso_week, template_version, state, checksum, data_fingerprint,
                  built_at, delivered_at, attempts, last_error
           FROM report_run ORDER BY iso_week, report_type, template_version"""
    ).fetchall()
    return [RunRecord(ReportKey(r[0], r[1], r[2]), *r[3:]) for r in rows]


def record_made(conn: sqlite3.Connection, key: ReportKey, checksum: str, data_fingerprint: str) -> None:
    """Log a saved workbook as made and waiting for delivery.

    Raises:
        sqlite3.IntegrityError: If the report is already logged; a made report is never replaced.
    """
    conn.execute(
        """INSERT INTO report_run
           (report_type, iso_week, template_version, state, checksum, data_fingerprint, built_at)
           VALUES (?, ?, ?, 'waiting', ?, ?, ?)""",
        (key.report_type, key.week, key.template_version, checksum, data_fingerprint, _now()),
    )


def record_attempt(conn: sqlite3.Connection, key: ReportKey, error: str | None) -> None:
    conn.execute(
        """UPDATE report_run SET attempts = attempts + 1, last_error = ?
           WHERE report_type = ? AND iso_week = ? AND template_version = ? AND state = 'waiting'""",
        (error, key.report_type, key.week, key.template_version),
    )


def record_error(conn: sqlite3.Connection, key: ReportKey, error: str) -> None:
    conn.execute(
        """UPDATE report_run SET last_error = ?
           WHERE report_type = ? AND iso_week = ? AND template_version = ?""",
        (error, key.report_type, key.week, key.template_version),
    )


def record_delivered(conn: sqlite3.Connection, key: ReportKey, attempted: bool) -> None:
    """Mark the report delivered; `attempted` counts this run's copy as a delivery attempt."""
    conn.execute(
        """UPDATE report_run SET state = 'delivered', delivered_at = ?, last_error = NULL,
               attempts = attempts + ?
           WHERE report_type = ? AND iso_week = ? AND template_version = ? AND state = 'waiting'""",
        (_now(), int(attempted), key.report_type, key.week, key.template_version),
    )


def _now() -> str:
    return to_utc_text(datetime.now(UTC))
