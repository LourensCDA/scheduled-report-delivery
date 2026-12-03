# Spec: weekly report (version 1)

One page. The README explains how to use it; this file states the rules the code and tests follow.

## Inputs and outputs

- **Input:** a SQLite database with the made-up workshop data (`event`, `attendance`, `stock_item`, `stock_movement`). All timestamps are UTC text `YYYY-MM-DDTHH:MM:SSZ`; the schema refuses any other format, so text comparison orders them correctly.
- **Output:** one Excel workbook per report, saved in `out/built/` and delivered as a copy to `out/delivered/`, plus a row in the `report_run` table.

## What identifies a record

| Record | Identity | Unique |
|---|---|---|
| Report | report type (`weekly-summary`), ISO week (`2026-W48`), template version (`1`) | one `report_run` row; file name `weekly-summary_2026-W48_v1.xlsx` |
| Report week | Monday 00:00 to the next Monday 00:00 in SAST (UTC+2 all year), start inclusive, end exclusive | ISO week number by the SAST calendar |
| Workbook | SHA-256 of the saved file, stored in the run log | |

## Workbook

- **Summary sheet:** report week, period, template version, events held, attendances, different members, items received, items issued, items at or below reorder level; then one row per stock item with opening, received, issued and closing quantity, reorder level and a low-stock flag.
- **Detail sheet:** one row per event that starts in the week: start (SAST wall-clock time), title, capacity, attended.
- Stock balances are the sum of movements up to a moment, so a past week gives the same figures whenever it is run.
- An empty week still gives both sheets, with zeros and a "No events this week" line.
- Text is always stored as a text cell, so a title such as `=SUM()` is never run as a formula. Characters Excel cannot store are removed.

## States of a report

```
not made (no row) ──workbook saved──▶ waiting ──copy to delivered/ ok──▶ delivered
                                       │  ▲
                                       └──┘ copy failed: stays waiting, next run retries the same workbook
```

| On a run, the report is | What happens |
|---|---|
| Not made | Build to a temp file, move it into `built/`, then log it as waiting. A failed build logs nothing and leaves no file. |
| Waiting | Check the saved workbook against the logged checksum, then deliver it. It is never rebuilt. |
| Delivered | Check the delivered file against the checksum and stop. Nothing is copied again. |

**Delivery** copies the saved workbook to a temp file in `delivered/`, checks its checksum, then hard-links it to the final name. A hard link fails if the name is taken, so a file is never overwritten and never seen half-written. The `delivered` folder must be on a drive with hard links (not FAT32 or exFAT).

**Recovery:** this check comes first for a waiting report, so it works even if the saved workbook was lost. If a file already has the delivered name, and its checksum matches the logged one, the report is marked delivered (the copy finished but the log was not updated). If the checksum differs, or something other than a file has that name, it is a conflict: the file is left alone and the report stays waiting.

**Source data changed later:** a made report is kept as it is. The run prints a note when the week's figures differ from those the workbook was made from. Publishing new figures needs a new template version, which is a new report identity.

**Concurrency:** a run holds an exclusive SQLite lock on `<db>.lock` from start to finish. A second run waits (default 60 s, `--wait`) and then sees the first run's result. The operating system releases the lock if the process dies.

**Scheduled runs:** without `--week`, a run makes the last complete week and first retries every earlier week whose current-version report is still waiting. The exit code is the highest of those runs.

**Unfinished weeks** are refused: a report is made once and kept, so it is only made after the week has ended.

## Errors

| Situation | Result | Exit code |
|---|---|---|
| Made and delivered now, recovered, or already delivered | summary printed | 0 |
| Week not finished, no database, build failed, saved workbook missing or changed, other file or database error | message; delivered state unchanged | 1 |
| Bad command-line arguments, including a week that does not exist (`2025-W53`) | usage message | 2 |
| Copy to `delivered/` failed | report stays waiting; error and attempt count logged | 3 |
| A different file has the delivered name, or a delivered file is missing or changed | nothing overwritten or copied | 4 |
| Another run still holds the lock after the wait | nothing done | 5 |

## Leave out (version 1)

Real email, real recipients, an installed scheduled task, rebuilding a report for corrected data under the same version, cleaning up temp files left by a crash mid-copy.
