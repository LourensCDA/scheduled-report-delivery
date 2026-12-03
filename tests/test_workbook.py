"""Workbook values are checked by reading cells, never by comparing files."""

from datetime import datetime

from helpers import add_rows, expected, read_detail, read_summary, run

from weekly_report.weeks import ReportWeek
from weekly_report.workbook import NO_EVENTS, NO_STOCK


def test_workbook_values_match_the_sample_data(db_path, out_dir):
    outcome = run(db_path, out_dir)
    want = expected("2026-W48.json")

    facts, stock = read_summary(outcome.delivered_path)
    assert facts == want["summary"]
    assert stock == want["stock"]

    events = read_detail(outcome.delivered_path)
    assert [[e[0].strftime("%Y-%m-%d %H:%M"), *e[1:]] for e in events] == want["events"]
    assert all(isinstance(e[0], datetime) for e in events)


def test_week_boundaries_follow_sast(db_path, out_dir):
    """Sun 23:30 SAST is in W48; Mon 00:15 SAST is W49 although both are Sunday in UTC."""
    after_w49 = datetime.fromisoformat("2026-12-08T00:00:00+00:00")
    w48 = [e[1] for e in read_detail(run(db_path, out_dir).delivered_path)]
    w49 = [
        e[1] for e in read_detail(run(db_path, out_dir, ReportWeek(2026, 49), now=after_w49).delivered_path)
    ]
    assert "Late-night star-gazing" in w48 and "Midnight kiln unload" not in w48
    assert w49[0] == "Midnight kiln unload"


def test_text_that_looks_like_a_formula_is_stored_as_text(db_path, out_dir):
    from openpyxl import load_workbook

    ws = load_workbook(run(db_path, out_dir).delivered_path)["Detail"]
    cell = ws["B3"]
    assert cell.value == "=SUM() basics: spreadsheets for beginners"
    assert cell.data_type == "s"


def test_week_with_no_data_gives_a_readable_empty_report(db_path, out_dir):
    outcome = run(db_path, out_dir, ReportWeek(2026, 40))

    facts, stock = read_summary(outcome.delivered_path)
    assert facts["Report week"] == "2026-W40"
    assert [facts[k] for k in ("Events held", "Attendances", "Different members", "Items received",
                               "Items issued", "Items at or below reorder level")] == [0] * 6  # fmt: skip
    assert stock == [[NO_STOCK, None, None, None, None, None, None, None]]
    assert read_detail(outcome.delivered_path) == [[NO_EVENTS, None, None, None]]


def test_empty_database_gives_an_empty_report(empty_db, out_dir):
    outcome = run(empty_db, out_dir)
    assert read_detail(outcome.delivered_path) == [[NO_EVENTS, None, None, None]]


def test_new_year_week_collects_across_the_year_end(db_path, out_dir):
    add_rows(
        db_path,
        """INSERT INTO event (title, starts_at, capacity) VALUES
           ('New Year repair cafe', '2027-01-01T08:00:00Z', 10),
           ('Sunday night owls', '2027-01-03T21:30:00Z', 10),
           ('First Monday', '2027-01-03T22:30:00Z', 10)""",
    )
    now = datetime.fromisoformat("2027-01-12T00:00:00+00:00")

    w53 = [e[1] for e in read_detail(run(db_path, out_dir, ReportWeek(2026, 53), now=now).delivered_path)]
    w01 = [e[1] for e in read_detail(run(db_path, out_dir, ReportWeek(2027, 1), now=now).delivered_path)]

    assert w53 == ["New Year repair cafe", "Sunday night owls"]
    assert w01 == ["First Monday"]
