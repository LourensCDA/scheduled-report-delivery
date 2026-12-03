"""One report run: build once, deliver once, recover from a failure at any step."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from weekly_report import store
from weekly_report.files import copy_no_overwrite, file_checksum, fsync_dir, fsync_file, temp_beside
from weekly_report.queries import collect
from weekly_report.store import DELIVERED, ReportKey, RunRecord
from weekly_report.weeks import ReportWeek
from weekly_report.workbook import REPORT_TYPE, TEMPLATE_VERSION, write_workbook

Hook = Callable[[str], None]
"""Called with a stage name ("build", "before_copy", "after_copy"); tests and demos raise from it."""

ALREADY_DELIVERED = "already_delivered"
DELIVERED_NOW = "delivered"
RECOVERED = "recovered"


class ReportError(Exception):
    """A failure the command line reports as a message and an exit code."""

    exit_code = 1


class WeekNotFinishedError(ReportError):
    pass


class BuildError(ReportError):
    pass


class SavedWorkbookError(ReportError):
    pass


class DeliveryFailedError(ReportError):
    exit_code = 3


class DeliveryConflictError(ReportError):
    exit_code = 4


class DeliveredFileError(ReportError):
    exit_code = 4


class RunInProgressError(ReportError):
    exit_code = 5


@dataclass(frozen=True)
class Outcome:
    """What a successful run did."""

    status: str  # DELIVERED_NOW, RECOVERED or ALREADY_DELIVERED
    record: RunRecord
    built: bool
    built_path: Path
    delivered_path: Path
    data_changed: bool  # the source figures differ from those the saved workbook was made from


def report_key(week: ReportWeek) -> ReportKey:
    return ReportKey(REPORT_TYPE, week.label, TEMPLATE_VERSION)


def run_report(
    db_path: Path,
    out_dir: Path,
    week: ReportWeek,
    *,
    now: datetime | None = None,
    wait_seconds: float = 60.0,
    hook: Hook | None = None,
) -> Outcome:
    """Make (if needed) and deliver the report for `week`.

    Runs are serialised by a lock beside the database: a second run started at the same time
    waits up to `wait_seconds` and then sees the first run's result.

    Raises:
        ReportError: A subclass says what went wrong and carries the exit code.
    """
    now = now or datetime.now(UTC)
    if not week.has_ended(now):
        raise WeekNotFinishedError(
            f"week {week} has not finished yet (it ends {week.end:%a %d %b %Y %H:%M} SAST); "
            "a report is made once and kept, so it is only made for a complete week"
        )
    key = report_key(week)
    built_path = out_dir / "built" / key.file_name
    delivered_path = out_dir / "delivered" / key.file_name
    with run_lock(db_path, wait_seconds):
        conn = store.connect(db_path)
        try:
            return _run_locked(conn, key, week, built_path, delivered_path, hook)
        finally:
            conn.close()


@contextmanager
def run_lock(db_path: Path, wait_seconds: float) -> Iterator[None]:
    """Hold an exclusive SQLite lock on `<db>.lock` for the whole run.

    The operating system releases it if the process dies, so a crash never leaves a stale lock.

    Raises:
        RunInProgressError: If another run still holds the lock after `wait_seconds`.
    """
    lock_path = db_path.with_name(db_path.name + ".lock")
    conn = sqlite3.connect(lock_path, timeout=wait_seconds, isolation_level=None)
    try:
        try:
            conn.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc):
                raise
            raise RunInProgressError(
                f"another report run is still in progress (waited {wait_seconds:g} s); try again later"
            ) from None
        try:
            yield
        finally:
            conn.execute("ROLLBACK")
    finally:
        conn.close()


def _run_locked(
    conn: sqlite3.Connection,
    key: ReportKey,
    week: ReportWeek,
    built_path: Path,
    delivered_path: Path,
    hook: Hook | None,
) -> Outcome:
    data = collect(conn, week)
    record = store.get_run(conn, key)
    built = record is None
    if record is None:
        checksum = _build(data, key, built_path, hook)
        store.record_made(conn, key, checksum, data.fingerprint())
        record = store.get_run(conn, key)
        assert record is not None

    def outcome(status: str) -> Outcome:
        final = store.get_run(conn, key)
        assert final is not None
        changed = final.data_fingerprint != data.fingerprint()
        return Outcome(status, final, built, built_path, delivered_path, changed)

    if record.state == DELIVERED:
        problem = _check(delivered_path, record.checksum)
        if problem:
            raise DeliveredFileError(
                f"the report was delivered at {record.delivered_at}, but {delivered_path} {problem}. "
                "Nothing was copied again; restore the file or check what changed it."
            )
        return outcome(ALREADY_DELIVERED)

    # Made and waiting. A file already at the delivered name settles it, even if built/ was lost.
    if delivered_path.exists() or delivered_path.is_symlink():
        return outcome(_adopt_existing(conn, key, record, delivered_path))

    # Otherwise deliver the saved workbook, never a fresh build.
    problem = _check(built_path, record.checksum)
    if problem:
        message = (
            f"the saved workbook {built_path} {problem}. The report was not rebuilt, because the "
            "delivered report must be the one that was made; restore the file to deliver it."
        )
        store.record_error(conn, key, message)
        raise SavedWorkbookError(message)

    try:
        if hook:
            hook("before_copy")
        copied = copy_no_overwrite(built_path, delivered_path, record.checksum)
    except OSError as exc:
        message = f"delivery to {delivered_path.parent} failed: {exc.strerror or exc}"
        store.record_attempt(conn, key, message)
        raise DeliveryFailedError(
            message + ". The report is waiting; the next run retries with the same workbook."
        ) from exc
    if not copied:  # a file appeared between the check and the copy
        return outcome(_adopt_existing(conn, key, record, delivered_path))
    if hook:
        hook("after_copy")
    store.record_delivered(conn, key, attempted=True)
    return outcome(DELIVERED_NOW)


def _build(data, key: ReportKey, built_path: Path, hook: Hook | None) -> str:
    """Write the workbook to a temp file, then move it into `built/`. Returns its checksum.

    Raises:
        BuildError: If anything fails; nothing is logged and no file is left behind.
    """
    try:
        tmp = temp_beside(built_path)
    except OSError as exc:
        raise BuildError(f"the report could not be built: {exc}") from exc
    try:
        write_workbook(data, key, tmp)
        if hook:
            hook("build")
        fsync_file(tmp)
        checksum = file_checksum(tmp)
        tmp.replace(built_path)
        fsync_dir(built_path.parent)
    except Exception as exc:
        raise BuildError(f"the report could not be built: {exc}") from exc
    finally:
        tmp.unlink(missing_ok=True)
    return checksum


def _adopt_existing(conn: sqlite3.Connection, key: ReportKey, record: RunRecord, delivered_path: Path) -> str:
    """A file is already at the delivered name: accept it if it is this report, else report a conflict."""
    if delivered_path.is_file() and file_checksum(delivered_path) == record.checksum:
        # The copy finished on an earlier run but the log was not updated (for example, a crash).
        store.record_delivered(conn, key, attempted=False)
        return RECOVERED
    message = (
        f"{delivered_path} already exists and is not the saved report. "
        "It was not overwritten: check which one is right, move the other aside, then run again."
    )
    store.record_error(conn, key, message)
    raise DeliveryConflictError(message)


def _check(path: Path, checksum: str) -> str | None:
    """Describe what is wrong with `path` compared with the logged checksum, or None if it matches."""
    if not path.is_file():
        return "is missing"
    if file_checksum(path) != checksum:
        return "does not match the checksum in the run log"
    return None
