"""The Excel workbook: a summary sheet and a detail sheet."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font
from openpyxl.worksheet.worksheet import Worksheet

from weekly_report.queries import ReportData
from weekly_report.store import ReportKey

REPORT_TYPE = "weekly-summary"
# Part of the report identity. Raise it when the layout or the figures change, so earlier
# weeks keep the file that was delivered and the new version is made and delivered separately.
TEMPLATE_VERSION = 1

STOCK_HEADER = ("Code", "Item", "Opening", "Received", "Issued", "Closing", "Reorder level", "Low stock")
EVENT_HEADER = ("Starts (SAST)", "Event", "Capacity", "Attended")
NO_EVENTS = "No events this week"
NO_STOCK = "No stock recorded by the end of this week"

_BOLD = Font(bold=True)


def write_workbook(data: ReportData, key: ReportKey, path: Path) -> None:
    """Save the report workbook to `path`."""
    wb = Workbook()
    wb.properties.creator = "scheduled-report-delivery"
    _summary_sheet(wb.active, data, key)
    _detail_sheet(wb.create_sheet("Detail"), data)
    wb.save(path)


def _summary_sheet(ws: Worksheet, data: ReportData, key: ReportKey) -> None:
    ws.title = "Summary"
    ws["A1"] = "Community workshop: weekly summary"
    ws["A1"].font = Font(bold=True, size=14)
    week = data.week
    facts = [
        ("Report week", week.label),
        ("Period (SAST)", f"{week.start:%a %d %b %Y %H:%M} to {week.end:%a %d %b %Y %H:%M}"),
        ("Template version", key.template_version),
        ("Events held", len(data.events)),
        ("Attendances", data.attendances),
        ("Different members", data.different_members),
        ("Items received", data.received),
        ("Items issued", data.issued),
        ("Items at or below reorder level", data.low_stock),
    ]
    row = 3
    for label, value in facts:
        _put(ws, row, 1, label).font = _BOLD
        _put(ws, row, 2, value)
        row += 1

    row += 1
    _header(ws, row, STOCK_HEADER)
    if not data.stock:
        _put(ws, row + 1, 1, NO_STOCK)
    for offset, item in enumerate(data.stock, start=1):
        values = (
            item.code, item.name, item.opening, item.received, item.issued,
            item.closing, item.reorder_level, "Yes" if item.low else "No",
        )  # fmt: skip
        for col, value in enumerate(values, start=1):
            _put(ws, row + offset, col, value)
    _widths(ws, [34, 40, 10, 10, 10, 10, 14, 10])


def _detail_sheet(ws: Worksheet, data: ReportData) -> None:
    _header(ws, 1, EVENT_HEADER)
    ws.freeze_panes = "A2"
    if not data.events:
        _put(ws, 2, 1, NO_EVENTS)
    for row, event in enumerate(data.events, start=2):
        # Excel has no time zones: write the SAST wall-clock time the header promises.
        _put(ws, row, 1, event.starts.replace(tzinfo=None)).number_format = "yyyy-mm-dd hh:mm"
        _put(ws, row, 2, event.title)
        _put(ws, row, 3, event.capacity)
        _put(ws, row, 4, event.attended)
    _widths(ws, [18, 48, 10, 10])


def _put(ws: Worksheet, row: int, col: int, value: object):
    """Write one cell. Text is always stored as text, so a title like '=SUM()' is never run as a formula."""
    cell = ws.cell(row=row, column=col)
    if isinstance(value, str):
        cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)
        cell.data_type = "s"
    else:
        cell.value = value
    return cell


def _header(ws: Worksheet, row: int, names: tuple[str, ...]) -> None:
    for col, name in enumerate(names, start=1):
        _put(ws, row, col, name).font = _BOLD


def _widths(ws: Worksheet, widths: list[int]) -> None:
    for col, width in enumerate(widths, start=1):
        ws.column_dimensions[chr(64 + col)].width = width
