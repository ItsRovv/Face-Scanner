"""Generate biweekly timesheet Excel workbooks matching the user's template.

Layout produced (column letters):

A   Day of Week
B,C Time In / Time Out  (period 1)
D,E Time In / Time Out  (period 2)
F,G Time In / Time Out  (period 3)
H   Total Hrs
I   Regular Hrs
J   Overtime
K   Sick Hrs
L   Holiday Hrs
M   Vacation Hrs
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

import config
from app.database import DayOverride, Employee, LocalDB, TimeLog


# ---------------------------------------------------------------------------
# Style palette - matches the reference template (blue header, light banding)
# ---------------------------------------------------------------------------
HEADER_FILL = PatternFill("solid", fgColor="4F81BD")
SUBHEADER_FILL = PatternFill("solid", fgColor="DCE6F1")
TOTAL_FILL = PatternFill("solid", fgColor="EFEFEF")
GRAND_FILL = PatternFill("solid", fgColor="C6EFCE")

HEADER_FONT = Font(name="Calibri", size=11, color="FFFFFF", bold=True)
TITLE_FONT = Font(name="Calibri", size=20, bold=True, color="1F4E78")
LABEL_FONT = Font(name="Calibri", size=11, bold=True, color="1F4E78")
BODY_FONT = Font(name="Calibri", size=11)
TOTAL_FONT = Font(name="Calibri", size=11, bold=True)
GRAND_FONT = Font(name="Calibri", size=14, bold=True, color="0B6623")

THIN = Side(border_style="thin", color="9DB2BF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

CENTER = Alignment(horizontal="center", vertical="center")
LEFT = Alignment(horizontal="left", vertical="center")
RIGHT = Alignment(horizontal="right", vertical="center")


# ---------------------------------------------------------------------------
# Aggregation helpers
# ---------------------------------------------------------------------------
@dataclass
class DayRow:
    day_label: str
    log_date: date
    periods: List[Tuple[Optional[str], Optional[str]]]  # up to 3
    worked_hours: float
    regular_hours: float
    overtime_hours: float
    sick_hours: float
    holiday_hours: float
    vacation_hours: float

    @property
    def total_hours(self) -> float:
        return (
            self.worked_hours
            + self.sick_hours
            + self.holiday_hours
            + self.vacation_hours
        )


def _fmt_time(ts: Optional[str]) -> Optional[str]:
    if not ts:
        return None
    try:
        return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").strftime("%I:%M %p").lstrip("0")
    except ValueError:
        return ts


def _hours_between(start: Optional[str], end: Optional[str]) -> float:
    if not start or not end:
        return 0.0
    try:
        a = datetime.strptime(start, "%Y-%m-%d %H:%M:%S")
        b = datetime.strptime(end, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return 0.0
    if b <= a:
        return 0.0
    return round((b - a).total_seconds() / 3600.0, 2)


def build_day_rows(
    week_start: date,
    logs: List[TimeLog],
    overrides: Dict[str, DayOverride],
) -> List[DayRow]:
    """Aggregate raw logs into one row per day for a 14-day window."""
    by_date: Dict[str, List[TimeLog]] = {}
    for log in logs:
        by_date.setdefault(log.log_date, []).append(log)

    rows: List[DayRow] = []
    for offset in range(14):
        day = week_start + timedelta(days=offset)
        key = day.isoformat()
        day_logs = sorted(by_date.get(key, []), key=lambda l: l.clock_in or "")
        periods: List[Tuple[Optional[str], Optional[str]]] = []
        worked = 0.0
        for log in day_logs[:3]:
            periods.append((_fmt_time(log.clock_in), _fmt_time(log.clock_out)))
            worked += _hours_between(log.clock_in, log.clock_out)
        while len(periods) < 3:
            periods.append((None, None))

        regular = min(worked, config.REGULAR_HOURS_PER_DAY)
        overtime = max(0.0, worked - config.REGULAR_HOURS_PER_DAY)

        ov = overrides.get(key)
        sick = ov.sick_hrs if ov else 0.0
        hol = ov.holiday_hrs if ov else 0.0
        vac = ov.vacation_hrs if ov else 0.0

        rows.append(
            DayRow(
                day_label=f"{day.strftime('%a')} {day.month}/{day.day}",
                log_date=day,
                periods=periods,
                worked_hours=round(worked, 2),
                regular_hours=round(regular, 2),
                overtime_hours=round(overtime, 2),
                sick_hours=sick,
                holiday_hours=hol,
                vacation_hours=vac,
            )
        )
    return rows


# ---------------------------------------------------------------------------
# Worksheet builder
# ---------------------------------------------------------------------------
COLUMN_HEADERS = [
    "Day of Week",
    "Time In",
    "Time Out",
    "Time In",
    "Time Out",
    "Time In",
    "Time Out",
    "Total Hrs",
    "Regular Hrs",
    "Overtime",
    "Sick Hrs",
    "Holiday Hrs",
    "Vacation Hrs",
]
NUM_COLS = len(COLUMN_HEADERS)  # 13 -> A..M


def _set_column_widths(ws: Worksheet) -> None:
    widths = [14, 11, 11, 11, 11, 11, 11, 11, 12, 11, 10, 12, 13]
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width


def _apply_border(ws: Worksheet, row_start: int, row_end: int) -> None:
    for r in range(row_start, row_end + 1):
        for c in range(1, NUM_COLS + 1):
            ws.cell(row=r, column=c).border = BORDER


def _write_header(ws: Worksheet, employee: Employee, week_start: date) -> int:
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=NUM_COLS)
    title_cell = ws.cell(row=1, column=1, value="Biweekly Employee Time Sheet")
    title_cell.font = TITLE_FONT
    title_cell.alignment = CENTER
    ws.row_dimensions[1].height = 32

    ws.cell(row=3, column=1, value="Employee Name:").font = LABEL_FONT
    ws.cell(row=3, column=1).alignment = RIGHT
    ws.merge_cells(start_row=3, start_column=2, end_row=3, end_column=6)
    ws.cell(row=3, column=2, value=employee.full_name).font = BODY_FONT

    ws.cell(row=3, column=8, value="Week Starting:").font = LABEL_FONT
    ws.cell(row=3, column=8).alignment = RIGHT
    ws.merge_cells(start_row=3, start_column=9, end_row=3, end_column=NUM_COLS)
    ws.cell(row=3, column=9, value=week_start.strftime("%m/%d/%Y")).font = BODY_FONT

    ws.cell(row=4, column=1, value="Manager Name:").font = LABEL_FONT
    ws.cell(row=4, column=1).alignment = RIGHT
    ws.merge_cells(start_row=4, start_column=2, end_row=4, end_column=6)
    ws.cell(row=4, column=2, value=employee.manager_name).font = BODY_FONT

    ws.cell(row=4, column=8, value="Employee Code:").font = LABEL_FONT
    ws.cell(row=4, column=8).alignment = RIGHT
    ws.merge_cells(start_row=4, start_column=9, end_row=4, end_column=NUM_COLS)
    ws.cell(row=4, column=9, value=employee.code).font = BODY_FONT

    # Column header row
    header_row = 6
    for col_idx, label in enumerate(COLUMN_HEADERS, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=label)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = CENTER
        cell.border = BORDER
    ws.row_dimensions[header_row].height = 32
    return header_row


def _write_day_row(ws: Worksheet, row_idx: int, row: DayRow) -> None:
    ws.cell(row=row_idx, column=1, value=row.day_label).alignment = LEFT
    cells = [
        (2, row.periods[0][0]),
        (3, row.periods[0][1]),
        (4, row.periods[1][0]),
        (5, row.periods[1][1]),
        (6, row.periods[2][0]),
        (7, row.periods[2][1]),
    ]
    for col, val in cells:
        cell = ws.cell(row=row_idx, column=col, value=val)
        cell.alignment = CENTER
        cell.font = BODY_FONT

    numeric_cols = [
        (8, row.total_hours),
        (9, row.regular_hours),
        (10, row.overtime_hours),
        (11, row.sick_hours),
        (12, row.holiday_hours),
        (13, row.vacation_hours),
    ]
    for col, val in numeric_cols:
        cell = ws.cell(row=row_idx, column=col, value=val)
        cell.number_format = "0.00"
        cell.alignment = CENTER
        cell.font = BODY_FONT


def _write_total_row(
    ws: Worksheet,
    row_idx: int,
    label: str,
    totals: Dict[str, float],
) -> None:
    ws.cell(row=row_idx, column=7, value=label).font = TOTAL_FONT
    ws.cell(row=row_idx, column=7).alignment = RIGHT
    ws.cell(row=row_idx, column=7).fill = TOTAL_FILL

    mapping = [
        (8, totals.get("total", 0.0)),
        (9, totals.get("regular", 0.0)),
        (10, totals.get("overtime", 0.0)),
        (11, totals.get("sick", 0.0)),
        (12, totals.get("holiday", 0.0)),
        (13, totals.get("vacation", 0.0)),
    ]
    for col, val in mapping:
        cell = ws.cell(row=row_idx, column=col, value=val)
        cell.number_format = "0.00"
        cell.alignment = CENTER
        cell.font = TOTAL_FONT
        cell.fill = TOTAL_FILL
        cell.border = BORDER


def _write_pay_rows(
    ws: Worksheet,
    start_row: int,
    employee: Employee,
    period_totals: Dict[str, float],
) -> Tuple[int, float]:
    # Rate / Hr row (columns I..M only - regular through vacation)
    rate_row = start_row
    ws.cell(row=rate_row, column=7, value="Rate /Hr:").font = TOTAL_FONT
    ws.cell(row=rate_row, column=7).alignment = RIGHT
    rates = [
        (9, employee.hourly_rate),
        (10, employee.overtime_rate),
        (11, employee.sick_rate),
        (12, employee.holiday_rate),
        (13, employee.vacation_rate),
    ]
    for col, val in rates:
        cell = ws.cell(row=rate_row, column=col, value=val)
        cell.number_format = "0.00"
        cell.alignment = CENTER
        cell.font = TOTAL_FONT
        cell.fill = SUBHEADER_FILL
        cell.border = BORDER

    # Total Pay row
    pay_row = start_row + 1
    ws.cell(row=pay_row, column=7, value="Total Pay:").font = TOTAL_FONT
    ws.cell(row=pay_row, column=7).alignment = RIGHT
    pays = {
        9: period_totals["regular"] * employee.hourly_rate,
        10: period_totals["overtime"] * employee.overtime_rate,
        11: period_totals["sick"] * employee.sick_rate,
        12: period_totals["holiday"] * employee.holiday_rate,
        13: period_totals["vacation"] * employee.vacation_rate,
    }
    for col, val in pays.items():
        cell = ws.cell(row=pay_row, column=col, value=round(val, 2))
        cell.number_format = "0.00"
        cell.alignment = CENTER
        cell.font = TOTAL_FONT
        cell.fill = SUBHEADER_FILL
        cell.border = BORDER

    grand_total = round(sum(pays.values()), 2)
    grand_row = pay_row + 2
    ws.cell(row=grand_row, column=7, value="Grand Total Pay:").font = GRAND_FONT
    ws.cell(row=grand_row, column=7).alignment = RIGHT
    grand_cell = ws.cell(row=grand_row, column=13, value=grand_total)
    grand_cell.number_format = "$#,##0.00"
    grand_cell.font = GRAND_FONT
    grand_cell.alignment = CENTER
    grand_cell.fill = GRAND_FILL
    grand_cell.border = BORDER

    sig_row = grand_row + 3
    ws.cell(row=sig_row, column=1, value="Employee Signature").font = LABEL_FONT
    ws.cell(row=sig_row, column=4, value="Date").font = LABEL_FONT
    ws.cell(row=sig_row + 2, column=1, value="Manager Signature").font = LABEL_FONT
    ws.cell(row=sig_row + 2, column=4, value="Date").font = LABEL_FONT
    for r in (sig_row, sig_row + 2):
        for c in (1, 4):
            ws.cell(row=r, column=c).border = Border(bottom=Side(border_style="thin", color="000000"))

    return grand_row, grand_total


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def export_biweekly_timesheet(
    db: LocalDB,
    employee: Employee,
    week_start: date,
    out_path: Path,
) -> Tuple[Path, float]:
    """Build a biweekly timesheet workbook and return (path, grand_total)."""
    end = week_start + timedelta(days=13)
    logs = db.list_logs_in_range(employee.code, week_start, end)
    overrides_list = db.get_overrides_in_range(employee.code, week_start, end)
    overrides = {o.log_date: o for o in overrides_list}
    rows = build_day_rows(week_start, logs, overrides)

    wb = Workbook()
    ws = wb.active
    ws.title = "Time Sheet"
    ws.sheet_view.showGridLines = False
    _set_column_widths(ws)

    header_row = _write_header(ws, employee, week_start)

    # Week 1: 7 day rows + total
    week1_start = header_row + 1
    for i in range(7):
        _write_day_row(ws, week1_start + i, rows[i])
    week1_total = week1_start + 7
    totals1 = {
        "total": round(sum(r.total_hours for r in rows[:7]), 2),
        "regular": round(sum(r.regular_hours for r in rows[:7]), 2),
        "overtime": round(sum(r.overtime_hours for r in rows[:7]), 2),
        "sick": round(sum(r.sick_hours for r in rows[:7]), 2),
        "holiday": round(sum(r.holiday_hours for r in rows[:7]), 2),
        "vacation": round(sum(r.vacation_hours for r in rows[:7]), 2),
    }
    _write_total_row(ws, week1_total, "Total Hrs:", totals1)

    # Spacer
    spacer = week1_total + 1

    # Week 2
    week2_start = spacer + 1
    for i in range(7):
        _write_day_row(ws, week2_start + i, rows[7 + i])
    week2_total = week2_start + 7
    totals2 = {
        "total": round(sum(r.total_hours for r in rows[7:]), 2),
        "regular": round(sum(r.regular_hours for r in rows[7:]), 2),
        "overtime": round(sum(r.overtime_hours for r in rows[7:]), 2),
        "sick": round(sum(r.sick_hours for r in rows[7:]), 2),
        "holiday": round(sum(r.holiday_hours for r in rows[7:]), 2),
        "vacation": round(sum(r.vacation_hours for r in rows[7:]), 2),
    }
    _write_total_row(ws, week2_total, "Total Hrs:", totals2)

    # Period totals + pay
    period_totals = {
        k: round(totals1[k] + totals2[k], 2)
        for k in ("total", "regular", "overtime", "sick", "holiday", "vacation")
    }
    grand_row, grand_total = _write_pay_rows(ws, week2_total + 1, employee, period_totals)

    # Borders for the data block (header through week2 total row)
    _apply_border(ws, header_row, week2_total)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    return out_path, grand_total


def default_export_filename(employee: Employee, week_start: date) -> str:
    safe = "".join(c if c.isalnum() else "_" for c in employee.full_name)
    return f"timesheet_{safe}_{week_start.isoformat()}.xlsx"
