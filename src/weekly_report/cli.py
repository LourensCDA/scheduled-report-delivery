"""Command line: `report seed`, `report run [--week 2026-W48]`, `report status`."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

from weekly_report import store
from weekly_report.runner import (
    ALREADY_DELIVERED,
    RECOVERED,
    Outcome,
    ReportError,
    report_key,
    run_report,
)
from weekly_report.weeks import ReportWeek, WeekError

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2  # argparse's own code for bad arguments


class SimulatedCrash(Exception):
    """Raised by --simulate-crash-after-copy to show recovery."""


def main(argv: list[str] | None = None) -> int:
    """Run the command line and return the exit code."""
    args = _build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except ReportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return exc.exit_code
    except sqlite3.Error as exc:
        print(f"database error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    except OSError as exc:
        print(f"error: {exc.strerror or exc}: {exc.filename or ''}".rstrip(": "), file=sys.stderr)
        return EXIT_FAILED


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="report", description="Weekly attendance and stock report as an Excel file."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    def add_db(cmd: argparse.ArgumentParser) -> None:
        cmd.add_argument("--db", type=Path, default=Path("data/workshop.db"), help="SQLite file")

    seed = commands.add_parser("seed", help="create the database with the made-up sample data")
    add_db(seed)
    seed.set_defaults(handler=_cmd_seed)

    run = commands.add_parser("run", help="make and deliver one week's report")
    add_db(run)
    run.add_argument(
        "--week",
        type=_week,
        help="ISO week such as 2026-W48 (default: the last complete week, in South African time)",
    )
    run.add_argument("--out", type=Path, default=Path("out"), help="folder for built/ and delivered/")
    run.add_argument(
        "--wait", type=float, default=60.0, metavar="SECONDS", help="how long to wait for another run"
    )
    demo = run.add_mutually_exclusive_group()
    demo.add_argument(
        "--simulate-delivery-failure",
        action="store_true",
        help="demo only: make the copy to delivered/ fail",
    )
    demo.add_argument(
        "--simulate-crash-after-copy",
        action="store_true",
        help="demo only: stop as if the process died after the copy, before the log was updated",
    )
    run.set_defaults(handler=_cmd_run)

    status = commands.add_parser("status", help="show the run log")
    add_db(status)
    status.set_defaults(handler=_cmd_status)
    return parser


def _cmd_seed(args: argparse.Namespace) -> int:
    conn = store.connect(args.db)
    try:
        if store.has_source_data(conn):
            print(f"{args.db} already has data; nothing changed.")
            return EXIT_OK
        store.load_sample_data(conn)
    finally:
        conn.close()
    print(f"Sample data written to {args.db}.")
    return EXIT_OK


def _cmd_run(args: argparse.Namespace) -> int:
    if not args.db.is_file():
        print(f"error: no database at {args.db}; run `report seed` first", file=sys.stderr)
        return EXIT_FAILED
    if args.week:
        return _run_one(args, args.week)
    # A scheduled run also retries earlier weeks still waiting for delivery, so one failed
    # copy is not left behind when the schedule moves on to the next week.
    latest = ReportWeek.last_completed(datetime.now(UTC))
    weeks = sorted({*_waiting_weeks(args.db), latest})
    return max(_run_one(args, week) for week in weeks)


def _run_one(args: argparse.Namespace, week: ReportWeek) -> int:
    """Run one week's report and return its exit code, reporting any failure on stderr."""
    key = report_key(week)
    print(
        f"Report {key.report_type} {week} v{key.template_version} "
        f"({week.start:%a %d %b %Y} to {week.end:%a %d %b %Y}, SAST)"
    )
    try:
        outcome = run_report(args.db, args.out, week, wait_seconds=args.wait, hook=_demo_hook(args))
    except SimulatedCrash as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_FAILED
    except ReportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return exc.exit_code
    _print_outcome(outcome)
    return EXIT_OK


def _waiting_weeks(db_path: Path) -> set[ReportWeek]:
    """Weeks whose current-version report was made but not yet delivered."""
    conn = store.connect(db_path)
    try:
        runs = store.list_runs(conn)
    finally:
        conn.close()
    return {
        ReportWeek.parse(run.key.week)
        for run in runs
        if run.state == store.WAITING and run.key == report_key(ReportWeek.parse(run.key.week))
    }


def _print_outcome(outcome: Outcome) -> None:
    short = outcome.record.checksum[:12]
    if outcome.built:
        print(f"Built: {outcome.built_path} (sha256 {short})")
    if outcome.status == ALREADY_DELIVERED:
        print(f"Already delivered at {outcome.record.delivered_at}; delivered file checked (sha256 {short}).")
    elif outcome.status == RECOVERED:
        print(
            "Found this report's file in delivered/ from an earlier run; "
            f"marked delivered: {outcome.delivered_path}"
        )
    else:
        print(f"Delivered: {outcome.delivered_path}")
    if outcome.data_changed:
        print(
            "Note: the source data for this week has changed since the report was made. The saved "
            "report was kept; publishing new figures needs a new template version."
        )


def _cmd_status(args: argparse.Namespace) -> int:
    if not args.db.is_file():
        print(f"No database at {args.db} yet.")
        return EXIT_OK
    conn = store.connect(args.db)
    try:
        runs = store.list_runs(conn)
    finally:
        conn.close()
    if not runs:
        print("No reports made yet.")
    for run in runs:
        state = f"delivered {run.delivered_at}" if run.delivered_at else "made, waiting for delivery"
        print(
            f"{run.key.week} {run.key.report_type} v{run.key.template_version}: {state}; "
            f"built {run.built_at}, attempts {run.attempts}, sha256 {run.checksum[:12]}"
        )
        if run.last_error:
            print(f"  last error: {run.last_error}")
    return EXIT_OK


def _demo_hook(args: argparse.Namespace):
    if args.simulate_delivery_failure:

        def fail_copy(stage: str) -> None:
            if stage == "before_copy":
                raise PermissionError(13, "simulated: the delivered folder is not writable")

        return fail_copy
    if args.simulate_crash_after_copy:

        def crash(stage: str) -> None:
            if stage == "after_copy":
                raise SimulatedCrash(
                    "Simulated crash after the copy, before the run log was updated. "
                    "Run the same command again: it finds the matching file and marks it delivered."
                )

        return crash
    return None


def _week(text: str) -> ReportWeek:
    try:
        return ReportWeek.parse(text)
    except WeekError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None
