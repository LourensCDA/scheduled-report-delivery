"""States, recovery and concurrency of a report run."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from helpers import NOW, W48, add_rows, files_in, read_summary, run, run_log

from weekly_report.files import file_checksum
from weekly_report.runner import (
    ALREADY_DELIVERED,
    DELIVERED_NOW,
    RECOVERED,
    BuildError,
    DeliveredFileError,
    DeliveryConflictError,
    DeliveryFailedError,
    RunInProgressError,
    SavedWorkbookError,
    WeekNotFinishedError,
)
from weekly_report.weeks import ReportWeek

NAME = "weekly-summary_2026-W48_v1.xlsx"


class Crash(Exception):
    pass


def fail_at(stage_wanted: str, error: BaseException):
    def hook(stage: str) -> None:
        if stage == stage_wanted:
            raise error

    return hook


def test_first_run_builds_and_delivers(db_path, out_dir):
    outcome = run(db_path, out_dir)

    assert outcome.status == DELIVERED_NOW and outcome.built
    assert files_in(out_dir / "delivered") == [NAME]
    [record] = run_log(db_path)
    assert (record.state, record.attempts, record.last_error) == ("delivered", 1, None)
    assert (
        record.checksum
        == file_checksum(out_dir / "delivered" / NAME)
        == file_checksum(out_dir / "built" / NAME)
    )


def test_delivered_report_is_verified_and_skipped(db_path, out_dir):
    run(db_path, out_dir)
    before = run_log(db_path)
    mtime = (out_dir / "delivered" / NAME).stat().st_mtime_ns

    outcome = run(db_path, out_dir)

    assert outcome.status == ALREADY_DELIVERED and not outcome.built
    assert run_log(db_path) == before
    assert (out_dir / "delivered" / NAME).stat().st_mtime_ns == mtime


def test_failed_build_leaves_no_record_and_no_file(db_path, out_dir):
    with pytest.raises(BuildError):
        run(db_path, out_dir, hook=fail_at("build", RuntimeError("disk full")))

    assert run_log(db_path) == []
    assert files_in(out_dir / "built") == []
    assert files_in(out_dir / "delivered") == []
    assert run(db_path, out_dir).status == DELIVERED_NOW  # the next run starts cleanly


def test_failed_delivery_is_retried_with_the_same_workbook(db_path, out_dir):
    with pytest.raises(DeliveryFailedError):
        run(db_path, out_dir, hook=fail_at("before_copy", PermissionError(13, "denied")))
    [waiting] = run_log(db_path)
    assert (waiting.state, waiting.attempts) == ("waiting", 1)
    assert "denied" in waiting.last_error
    assert files_in(out_dir / "delivered") == []

    # New attendance arrives before the retry: the retry still delivers the workbook already made.
    add_rows(db_path, "INSERT INTO attendance (event_id, member_code) VALUES (7, 'M099')")
    outcome = run(db_path, out_dir)

    assert outcome.status == DELIVERED_NOW and not outcome.built and outcome.data_changed
    [record] = run_log(db_path)
    assert (record.state, record.attempts, record.last_error) == ("delivered", 2, None)
    assert file_checksum(out_dir / "delivered" / NAME) == waiting.checksum
    assert read_summary(out_dir / "delivered" / NAME)[0]["Attendances"] == 14


def test_crash_after_copy_is_recovered_without_a_second_copy(db_path, out_dir):
    with pytest.raises(Crash):
        run(db_path, out_dir, hook=fail_at("after_copy", Crash()))
    [waiting] = run_log(db_path)
    assert waiting.state == "waiting"
    assert files_in(out_dir / "delivered") == [NAME]
    mtime = (out_dir / "delivered" / NAME).stat().st_mtime_ns

    outcome = run(db_path, out_dir, hook=fail_at("before_copy", AssertionError("must not copy again")))

    assert outcome.status == RECOVERED
    assert run_log(db_path)[0].state == "delivered"
    assert files_in(out_dir / "delivered") == [NAME]
    assert (out_dir / "delivered" / NAME).stat().st_mtime_ns == mtime


def test_conflicting_file_in_delivered_is_reported_not_overwritten(db_path, out_dir):
    (out_dir / "delivered").mkdir(parents=True)
    (out_dir / "delivered" / NAME).write_bytes(b"someone else's file")

    with pytest.raises(DeliveryConflictError, match="not overwritten"):
        run(db_path, out_dir)

    assert (out_dir / "delivered" / NAME).read_bytes() == b"someone else's file"
    [record] = run_log(db_path)
    assert record.state == "waiting" and "is not the saved report" in record.last_error

    (out_dir / "delivered" / NAME).unlink()  # a person moves it aside
    assert run(db_path, out_dir).status == DELIVERED_NOW


def test_file_appearing_during_the_copy_is_a_conflict(db_path, out_dir):
    def sneak_in(stage: str) -> None:
        if stage == "before_copy":
            (out_dir / "delivered").mkdir(parents=True, exist_ok=True)
            (out_dir / "delivered" / NAME).write_bytes(b"raced in")

    with pytest.raises(DeliveryConflictError):
        run(db_path, out_dir, hook=sneak_in)
    assert (out_dir / "delivered" / NAME).read_bytes() == b"raced in"
    assert files_in(out_dir / "delivered") == [NAME]  # no temp file left behind


def test_two_runs_started_together_end_with_one_delivered_file(db_path, out_dir):
    first_holds_lock = threading.Event()
    outcomes, errors = [], []

    def slow(stage: str) -> None:
        if stage == "before_copy":
            first_holds_lock.set()
            time.sleep(0.5)

    def go(hook=None):
        try:
            outcomes.append(run(db_path, out_dir, hook=hook))
        except Exception as exc:  # pragma: no cover - shown in the assertion
            errors.append(exc)

    first = threading.Thread(target=go, args=(slow,))
    first.start()
    assert first_holds_lock.wait(10)
    second = threading.Thread(target=go)
    second.start()
    first.join()
    second.join()

    assert errors == []
    assert sorted(o.status for o in outcomes) == [ALREADY_DELIVERED, DELIVERED_NOW]
    assert files_in(out_dir / "delivered") == [NAME]
    assert len(run_log(db_path)) == 1


def test_second_run_gives_up_after_the_wait(db_path, out_dir):
    holding, release = threading.Event(), threading.Event()

    def hold(stage: str) -> None:
        if stage == "before_copy":
            holding.set()
            release.wait(10)

    first = threading.Thread(target=run, args=(db_path, out_dir), kwargs={"hook": hold})
    first.start()
    try:
        assert holding.wait(10)
        with pytest.raises(RunInProgressError):
            run(db_path, out_dir, wait_seconds=0.2)
    finally:
        release.set()
        first.join()
    assert run_log(db_path)[0].state == "delivered"


def test_changed_source_data_does_not_rebuild_a_made_report(db_path, out_dir):
    run(db_path, out_dir)
    checksum = run_log(db_path)[0].checksum
    add_rows(db_path, "INSERT INTO attendance (event_id, member_code) VALUES (7, 'M099')")

    outcome = run(db_path, out_dir)

    assert outcome.status == ALREADY_DELIVERED and outcome.data_changed and not outcome.built
    assert file_checksum(out_dir / "delivered" / NAME) == file_checksum(out_dir / "built" / NAME) == checksum


def test_missing_saved_workbook_is_not_silently_rebuilt(db_path, out_dir):
    with pytest.raises(DeliveryFailedError):
        run(db_path, out_dir, hook=fail_at("before_copy", OSError(5, "I/O error")))
    (out_dir / "built" / NAME).unlink()

    with pytest.raises(SavedWorkbookError, match="is missing"):
        run(db_path, out_dir)
    assert run_log(db_path)[0].state == "waiting"
    assert files_in(out_dir / "delivered") == []


@pytest.mark.parametrize("damage", ["delete", "change"])
def test_delivered_file_problem_is_reported_and_not_recopied(db_path, out_dir, damage):
    run(db_path, out_dir)
    target = out_dir / "delivered" / NAME
    if damage == "delete":
        target.unlink()
    else:
        target.write_bytes(b"edited")

    with pytest.raises(DeliveredFileError):
        run(db_path, out_dir)
    assert files_in(out_dir / "delivered") == ([] if damage == "delete" else [NAME])


def test_unfinished_week_is_refused(db_path, out_dir):
    with pytest.raises(WeekNotFinishedError):
        run(db_path, out_dir, ReportWeek.containing(NOW))
    assert run_log(db_path) == []


def test_each_week_is_its_own_report(db_path, out_dir):
    run(db_path, out_dir, W48)
    run(db_path, out_dir, ReportWeek(2026, 47))
    assert [r.key.week for r in run_log(db_path)] == ["2026-W47", "2026-W48"]
    assert len(files_in(out_dir / "delivered")) == 2


def test_recovery_works_even_if_the_saved_workbook_is_gone(db_path, out_dir):
    with pytest.raises(Crash):
        run(db_path, out_dir, hook=fail_at("after_copy", Crash()))
    (out_dir / "built" / NAME).unlink()

    assert run(db_path, out_dir).status == RECOVERED


def test_folder_at_the_delivered_name_is_a_conflict(db_path, out_dir):
    (out_dir / "delivered" / NAME).mkdir(parents=True)
    with pytest.raises(DeliveryConflictError):
        run(db_path, out_dir)


def test_failed_temp_clean_up_does_not_fail_a_finished_copy(db_path, out_dir, monkeypatch):
    real_unlink = Path.unlink

    def stubborn(self, missing_ok=False):
        if self.name.endswith(".tmp") and self.parent.name == "delivered":
            raise PermissionError(13, "held by a scanner")
        return real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", stubborn)
    assert run(db_path, out_dir).status == DELIVERED_NOW
    assert run_log(db_path)[0].state == "delivered"
