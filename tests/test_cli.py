"""The command line, run in-process and (for concurrency) as real processes."""

from __future__ import annotations

import subprocess
import sys

from helpers import files_in, run_log

from weekly_report.cli import main


def args(db_path, out_dir, *extra):
    return ["run", "--db", str(db_path), "--out", str(out_dir), "--week", "2026-W48", *extra]


def test_seed_then_run_then_rerun(tmp_path, capsys):
    db, out = tmp_path / "data" / "workshop.db", tmp_path / "out"
    assert main(["seed", "--db", str(db)]) == 0
    assert main(["seed", "--db", str(db)]) == 0
    assert "already has data" in capsys.readouterr().out

    assert main(args(db, out)) == 0
    assert "Delivered:" in capsys.readouterr().out
    assert main(args(db, out)) == 0
    assert "Already delivered" in capsys.readouterr().out


def test_failure_and_recovery_exit_codes(db_path, out_dir, capsys):
    assert main(args(db_path, out_dir, "--simulate-delivery-failure")) == 3
    assert "waiting" in capsys.readouterr().err
    assert main(args(db_path, out_dir)) == 0

    week47 = ["run", "--db", str(db_path), "--out", str(out_dir), "--week", "2026-W47"]
    assert main([*week47, "--simulate-crash-after-copy"]) == 1
    assert main(week47) == 0
    assert "marked delivered" in capsys.readouterr().out


def test_conflict_exit_code(db_path, out_dir, capsys):
    (out_dir / "delivered").mkdir(parents=True)
    (out_dir / "delivered" / "weekly-summary_2026-W48_v1.xlsx").write_text("other")
    assert main(args(db_path, out_dir)) == 4
    assert "not overwritten" in capsys.readouterr().err


def test_bad_week_and_missing_database(tmp_path, capsys):
    assert main(["run", "--db", str(tmp_path / "none.db"), "--week", "2026-W48"]) == 1
    assert "report seed" in capsys.readouterr().err
    try:
        main(["run", "--week", "2025-W53"])
    except SystemExit as exc:
        assert exc.code == 2
    assert "2025 has no week 53" in capsys.readouterr().err


def test_status(db_path, out_dir, capsys):
    main(args(db_path, out_dir, "--simulate-delivery-failure"))
    capsys.readouterr()
    assert main(["status", "--db", str(db_path)]) == 0
    out = capsys.readouterr().out
    assert "2026-W48 weekly-summary v1: made, waiting for delivery" in out
    assert "last error:" in out


def test_two_processes_started_together_deliver_once(db_path, out_dir):
    command = [sys.executable, "-m", "weekly_report", *args(db_path, out_dir)]
    procs = [
        subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(3)
    ]
    results = [p.communicate(timeout=60) for p in procs]

    assert [p.returncode for p in procs] == [0, 0, 0], results
    joined = "".join(out for out, _err in results)
    assert joined.count("Delivered:") == 1
    assert joined.count("Already delivered") == 2
    assert files_in(out_dir / "delivered") == ["weekly-summary_2026-W48_v1.xlsx"]
    assert len(run_log(db_path)) == 1


def test_run_without_week_also_retries_earlier_waiting_reports(db_path, out_dir, capsys):
    week47 = ["run", "--db", str(db_path), "--out", str(out_dir), "--week", "2026-W47"]
    assert main([*week47, "--simulate-delivery-failure"]) == 3
    capsys.readouterr()

    assert main(["run", "--db", str(db_path), "--out", str(out_dir)]) == 0

    out = capsys.readouterr().out
    assert "2026-W47" in out
    assert {r.key.week: r.state for r in run_log(db_path)}["2026-W47"] == "delivered"
