"""Helpers for reading back workbooks and the run log."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from openpyxl import load_workbook

from weekly_report import store
from weekly_report.runner import run_report
from weekly_report.weeks import ReportWeek

ROOT = Path(__file__).resolve().parent.parent
EXPECTED = ROOT / "expected"
# A fixed "now" after every sample week has ended.
NOW = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
W48 = ReportWeek(2026, 48)


def expected(name: str) -> dict:
    return json.loads((EXPECTED / name).read_text(encoding="utf-8"))


def run(db_path: Path, out_dir: Path, week: ReportWeek = W48, **kwargs):
    kwargs.setdefault("now", NOW)
    return run_report(db_path, out_dir, week, **kwargs)


def read_summary(path: Path) -> tuple[dict, list[list]]:
    """Return the Summary sheet's label/value facts and its stock table rows (header excluded)."""
    ws = load_workbook(path)["Summary"]
    rows = [[c.value for c in row] for row in ws.iter_rows(min_row=3)]
    facts: dict = {}
    index = 0
    while rows[index][0] is not None:
        facts[rows[index][0]] = rows[index][1]
        index += 1
    header_at = next(i for i, r in enumerate(rows) if r[0] == "Code")
    stock = [r[:8] for r in rows[header_at + 1 :] if r[0] is not None]
    return facts, stock


def read_detail(path: Path) -> list[list]:
    ws = load_workbook(path)["Detail"]
    return [[c.value for c in row] for row in ws.iter_rows(min_row=2) if row[0].value is not None]


def run_log(db_path: Path) -> list[store.RunRecord]:
    conn = store.connect(db_path)
    try:
        return store.list_runs(conn)
    finally:
        conn.close()


def files_in(folder: Path) -> list[str]:
    """Every file name in the folder, hidden temp files included."""
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def add_rows(db_path: Path, sql: str, params: tuple = ()) -> None:
    conn = store.connect(db_path)
    try:
        conn.execute(sql, params)
    finally:
        conn.close()
