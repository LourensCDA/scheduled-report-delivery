# scheduled-report-delivery: weekly report

A Python command that makes a weekly attendance and stock summary for a community workshop as an Excel file and delivers it to a folder. Each report is made once and delivered once: a re-run, a failed copy or a crash part-way through never produces a second copy, and never replaces a delivered file.

## Install, run and test

You need Python 3.11 or newer, built with SQLite 3.37 or newer (true of the python.org installers and current Linux distributions). No other services are needed.

**Windows (PowerShell)**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1   # if scripts are blocked: Set-ExecutionPolicy -Scope Process RemoteSigned
python -m pip install -e ".[dev]"
```

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

Then, on any system:

```text
report seed                    # create data/workshop.db with the made-up sample data
report run --week 2026-W48     # make out/built/... and deliver it to out/delivered/
report run --week 2026-W48     # run again: checks the delivered file, does nothing else
report status                  # the run log

python -m pytest               # tests
python -m ruff check .         # lint
python -m ruff format --check .
```

`python -m weekly_report <command>` works the same as `report <command>`. Use `--db` and `--out` to point at other files. Without `--week`, `report run` makes the last complete week in South African time, and first retries any earlier week whose report is still waiting for delivery.

### Failure and recovery

```text
report run --week 2026-W47 --simulate-delivery-failure   # workbook made, copy fails (exit 3)
report status                                            # 2026-W47 ... made, waiting for delivery
report run --week 2026-W47                               # delivers the same workbook, not a new one

report run --week 2026-W46 --simulate-crash-after-copy   # file copied, log not updated (exit 1)
report run --week 2026-W46                               # finds the matching file and marks it delivered
```

If a different file is already in `out/delivered/` under the report's name, the run exits with code 4 and leaves that file alone. Move one of them aside and run again. All exit codes are listed in [SPEC.md](SPEC.md).

### Scheduling

The project does not install a scheduled task. To run it every Monday morning, point your scheduler at the command with no `--week`; it works out the week that has just ended, in South African time, whatever the machine's time zone. Schedule it for any time after Monday 00:00 SAST.

Windows Task Scheduler (from PowerShell, with your own paths):

```powershell
schtasks /Create /TN "Workshop weekly report" /SC WEEKLY /D MON /ST 06:00 /TR "C:\path\to\repo\.venv\Scripts\report.exe run --db C:\path\to\repo\data\workshop.db --out C:\path\to\repo\out"
```

cron (Linux or macOS), `crontab -e`:

```text
0 6 * * 1  cd /path/to/repo && .venv/bin/report run >> out/report.log 2>&1
```

If a scheduled run fails, running the same command again is always safe, and a copy that failed one week is retried by the next scheduled run.

## Example

```text
> report run --week 2026-W48
Report weekly-summary 2026-W48 v1 (Mon 23 Nov 2026 to Mon 30 Nov 2026, SAST)
Built: out\built\weekly-summary_2026-W48_v1.xlsx (sha256 bbb76c6ab080)
Delivered: out\delivered\weekly-summary_2026-W48_v1.xlsx

> report run --week 2026-W48
Report weekly-summary 2026-W48 v1 (Mon 23 Nov 2026 to Mon 30 Nov 2026, SAST)
Already delivered at 2026-12-03T18:29:06Z; delivered file checked (sha256 bbb76c6ab080).
```

The checksum and times you see will differ. The workbook's **Summary** sheet for 2026-W48:

| | |
|---|---|
| Report week | 2026-W48 |
| Period (SAST) | Mon 23 Nov 2026 00:00 to Mon 30 Nov 2026 00:00 |
| Template version | 1 |
| Events held | 5 |
| Attendances | 14 |
| Different members | 12 |
| Items received | 12 |
| Items issued | 39 |
| Items at or below reorder level | 3 |

| Code | Item | Opening | Received | Issued | Closing | Reorder level | Low stock |
|---|---|---:|---:|---:|---:|---:|---|
| BIT-007 | Drill bit set (13 pc) | 4 | 0 | 2 | 2 | 2 | Yes |
| GLS-006 | Safety glasses | 12 | 0 | 8 | 4 | 5 | Yes |
| GLU-003 | Wood glue 500 ml | 18 | 12 | 10 | 20 | 10 | No |
| HAM-001 | Claw hammer 450 g | 8 | 0 | 1 | 7 | 3 | No |
| SND-009 | Sandpaper pack (assorted) | 30 | 0 | 18 | 12 | 15 | Yes |

The **Detail** sheet lists the five events with start time, capacity and attendance. The sample data includes rows a few minutes either side of Monday 00:00 SAST, which is still Sunday in UTC, and an event titled `=SUM() basics` that must stay text. The tests read the cells and compare them with [`expected/2026-W48.json`](expected/2026-W48.json).

## Design choice: the delivered file is the proof of delivery

The step that can go wrong is between "the file was copied" and "the log says so". Rather than trust the log alone, each report's workbook checksum is stored when it is made, and the file in `delivered/` is checked against it. A matching file means the copy happened, so the run marks it delivered instead of copying again. A different file under that name is reported, never overwritten. The copy itself is a hard link from a checked temp file, which fails if the name is taken, so a file is never replaced or half-written, even by two runs at once. A lock beside the database also makes a second run wait for the first.

## What it does not do

It does not send email, know about real recipients, or install a scheduled task. The `delivered` folder must be on a drive that supports hard links (NTFS, or any usual Linux or macOS file system; not FAT32 or exFAT). A real mail provider would need its own way of not sending twice, because unlike a file there is nothing to check afterwards. It also does not rebuild a report when old data is corrected; that needs a new template version.

All data in this repository is made up: the workshop, the events, the members and the stock. Licence: not chosen yet (to be added before publishing).
