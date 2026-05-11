"""Timesheet view: select employee + biweekly window, edit overrides, export."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Dict, List, Optional

import customtkinter as ctk
import pyzipper

import config
from app.database import DayOverride, Employee, LocalDB, monday_of
from app.excel_export import (
    build_day_rows,
    default_export_filename,
    export_biweekly_timesheet,
)
from app.security import SecurityManager
from app.ui.components import StatusBanner, confirm


class TimesheetView(ctk.CTkFrame):
    def __init__(self, master, db: LocalDB, security: SecurityManager) -> None:
        super().__init__(master, fg_color="transparent")
        self.db = db
        self.security = security

        self._employees: List[Employee] = []
        self._current_emp: Optional[Employee] = None
        self._week_start: date = monday_of(date.today())
        self._build_ui()

    # ---------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(
            self,
            text="Employee Time Sheet",
            font=ctk.CTkFont(size=22, weight="bold"),
        ).grid(row=0, column=0, sticky="w", padx=24, pady=(20, 6))

        # ---- toolbar
        bar = ctk.CTkFrame(self, corner_radius=12)
        bar.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 12))
        for col, w in enumerate((0, 0, 0, 0, 0, 0, 1)):
            bar.grid_columnconfigure(col, weight=w)

        ctk.CTkLabel(bar, text="Employee").grid(row=0, column=0, padx=(16, 6), pady=14, sticky="w")
        self.emp_menu = ctk.CTkOptionMenu(
            bar, values=["(none)"], command=self._on_emp_changed, width=240,
        )
        self.emp_menu.grid(row=0, column=1, padx=6, pady=14)

        ctk.CTkLabel(bar, text="Week Starts").grid(row=0, column=2, padx=(16, 6), pady=14, sticky="w")
        self.date_entry = ctk.CTkEntry(bar, width=130, placeholder_text="YYYY-MM-DD")
        self.date_entry.grid(row=0, column=3, padx=6, pady=14)
        self.date_entry.insert(0, self._week_start.isoformat())

        ctk.CTkButton(bar, text="<", width=32, command=lambda: self._shift_week(-14)).grid(
            row=0, column=4, padx=(6, 2), pady=14
        )
        ctk.CTkButton(bar, text=">", width=32, command=lambda: self._shift_week(14)).grid(
            row=0, column=5, padx=2, pady=14
        )
        ctk.CTkButton(bar, text="Apply", width=80, command=self._apply_filters).grid(
            row=0, column=6, padx=(8, 16), pady=14, sticky="e"
        )

        # ---- table
        table_frame = ctk.CTkFrame(self, corner_radius=12)
        table_frame.grid(row=2, column=0, sticky="nsew", padx=24, pady=(0, 12))
        table_frame.grid_columnconfigure(0, weight=1)
        table_frame.grid_rowconfigure(0, weight=1)

        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Timesheet.Treeview",
            background="#1f2227",
            foreground="#eaecef",
            fieldbackground="#1f2227",
            rowheight=26,
            bordercolor="#1f2227",
            borderwidth=0,
        )
        style.configure(
            "Timesheet.Treeview.Heading",
            background="#4F81BD",
            foreground="#FFFFFF",
            font=("Calibri", 11, "bold"),
        )
        style.map("Timesheet.Treeview", background=[("selected", "#1f6feb")])

        columns = (
            "day", "in1", "out1", "in2", "out2", "in3", "out3",
            "total", "regular", "ot", "sick", "holiday", "vacation",
        )
        self.tree = ttk.Treeview(
            table_frame,
            columns=columns,
            show="headings",
            style="Timesheet.Treeview",
            selectmode="browse",
        )
        headings = [
            ("day", "Day", 110, "w"),
            ("in1", "In 1", 80, "center"),
            ("out1", "Out 1", 80, "center"),
            ("in2", "In 2", 80, "center"),
            ("out2", "Out 2", 80, "center"),
            ("in3", "In 3", 80, "center"),
            ("out3", "Out 3", 80, "center"),
            ("total", "Total", 70, "center"),
            ("regular", "Regular", 80, "center"),
            ("ot", "OT", 60, "center"),
            ("sick", "Sick", 60, "center"),
            ("holiday", "Holiday", 70, "center"),
            ("vacation", "Vacation", 80, "center"),
        ]
        for cid, label, width, anchor in headings:
            self.tree.heading(cid, text=label)
            self.tree.column(cid, width=width, anchor=anchor)
        self.tree.tag_configure("week_total", background="#2c3036", foreground="#FFFFFF",
                                font=("Calibri", 10, "bold"))
        self.tree.tag_configure("grand_total", background="#0B6623", foreground="#FFFFFF",
                                 font=("Calibri", 11, "bold"))
        self.tree.tag_configure("week_two", background="#22262b")
        self.tree.bind("<Double-1>", self._on_row_double_click)
        self.tree.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)

        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.grid(row=0, column=1, sticky="ns", pady=10)

        # ---- bottom actions
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=3, column=0, sticky="ew", padx=24, pady=(0, 24))
        bottom.grid_columnconfigure(3, weight=1)

        ctk.CTkButton(
            bottom, text="Edit Day...", width=120, height=38, command=self._edit_selected,
            fg_color="#444", hover_color="#333",
        ).grid(row=0, column=0, padx=(0, 8))
        ctk.CTkButton(
            bottom, text="Export to Excel", width=160, height=38, command=self._export_excel,
            font=ctk.CTkFont(weight="bold"),
        ).grid(row=0, column=1, padx=8)
        ctk.CTkButton(
            bottom, text="Export Encrypted ZIP", width=180, height=38, command=self._export_zip,
            fg_color="#0B6623", hover_color="#0a5520",
        ).grid(row=0, column=2, padx=8)

        self.banner = StatusBanner(bottom)
        self.banner.grid(row=0, column=3, padx=(16, 0), sticky="ew")

    # --------------------------------------------------------- show / hide
    def on_show(self) -> None:
        self._refresh_employee_options()
        self._reload_table()

    def on_hide(self) -> None:
        pass

    # -------------------------------------------------------- employee menu
    def _refresh_employee_options(self) -> None:
        self._employees = self.db.list_employees(include_inactive=True)
        if not self._employees:
            self.emp_menu.configure(values=["(no employees)"])
            self.emp_menu.set("(no employees)")
            self._current_emp = None
            return
        labels = [f"{e.code}  -  {e.full_name}" for e in self._employees]
        self.emp_menu.configure(values=labels)
        if self._current_emp is None or self._current_emp.code not in {e.code for e in self._employees}:
            self.emp_menu.set(labels[0])
            self._current_emp = self._employees[0]
        else:
            for e, label in zip(self._employees, labels):
                if e.code == self._current_emp.code:
                    self.emp_menu.set(label)
                    self._current_emp = e
                    break

    def _on_emp_changed(self, label: str) -> None:
        code = label.split("  -  ")[0]
        for e in self._employees:
            if e.code == code:
                self._current_emp = e
                break
        self._reload_table()

    # ------------------------------------------------------------ filters
    def _apply_filters(self) -> None:
        try:
            d = datetime.strptime(self.date_entry.get().strip(), "%Y-%m-%d").date()
            self._week_start = d
        except ValueError:
            self.banner.show("Invalid date - use YYYY-MM-DD.", kind="error", auto_clear_ms=3000)
            return
        self._reload_table()

    def _shift_week(self, days: int) -> None:
        self._week_start = self._week_start + timedelta(days=days)
        self.date_entry.delete(0, "end")
        self.date_entry.insert(0, self._week_start.isoformat())
        self._reload_table()

    # --------------------------------------------------------------- table
    def _reload_table(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)
        if self._current_emp is None:
            return

        emp = self._current_emp
        end = self._week_start + timedelta(days=13)
        logs = self.db.list_logs_in_range(emp.code, self._week_start, end)
        overrides_list = self.db.get_overrides_in_range(emp.code, self._week_start, end)
        overrides: Dict[str, DayOverride] = {o.log_date: o for o in overrides_list}
        rows = build_day_rows(self._week_start, logs, overrides)

        def fmt(v: Optional[str]) -> str:
            return v if v else ""

        period_totals = {k: 0.0 for k in ("total", "regular", "overtime", "sick", "holiday", "vacation")}

        for week_idx in (0, 1):
            sub = rows[week_idx * 7 : (week_idx + 1) * 7]
            tag = ("week_two",) if week_idx == 1 else ()
            for r in sub:
                self.tree.insert(
                    "", "end",
                    iid=f"day::{r.log_date.isoformat()}",
                    tags=tag,
                    values=(
                        r.day_label,
                        fmt(r.periods[0][0]), fmt(r.periods[0][1]),
                        fmt(r.periods[1][0]), fmt(r.periods[1][1]),
                        fmt(r.periods[2][0]), fmt(r.periods[2][1]),
                        f"{r.total_hours:.2f}",
                        f"{r.regular_hours:.2f}",
                        f"{r.overtime_hours:.2f}",
                        f"{r.sick_hours:.2f}",
                        f"{r.holiday_hours:.2f}",
                        f"{r.vacation_hours:.2f}",
                    ),
                )
            week_totals = {
                "total": sum(x.total_hours for x in sub),
                "regular": sum(x.regular_hours for x in sub),
                "overtime": sum(x.overtime_hours for x in sub),
                "sick": sum(x.sick_hours for x in sub),
                "holiday": sum(x.holiday_hours for x in sub),
                "vacation": sum(x.vacation_hours for x in sub),
            }
            for k, v in week_totals.items():
                period_totals[k] += v
            self.tree.insert(
                "", "end",
                tags=("week_total",),
                values=(
                    f"Total Hrs (Week {week_idx + 1})",
                    "", "", "", "", "", "",
                    f"{week_totals['total']:.2f}",
                    f"{week_totals['regular']:.2f}",
                    f"{week_totals['overtime']:.2f}",
                    f"{week_totals['sick']:.2f}",
                    f"{week_totals['holiday']:.2f}",
                    f"{week_totals['vacation']:.2f}",
                ),
            )

        # Pay summary line
        grand = (
            period_totals["regular"] * emp.hourly_rate
            + period_totals["overtime"] * emp.overtime_rate
            + period_totals["sick"] * emp.sick_rate
            + period_totals["holiday"] * emp.holiday_rate
            + period_totals["vacation"] * emp.vacation_rate
        )
        self.tree.insert(
            "", "end",
            tags=("grand_total",),
            values=(
                "Grand Total Pay",
                "", "", "", "", "", "",
                f"{period_totals['total']:.2f}",
                f"${grand:,.2f}",
                "", "", "", "",
            ),
        )

    # ------------------------------------------------------------- editing
    def _on_row_double_click(self, _event) -> None:
        self._edit_selected()

    def _edit_selected(self) -> None:
        if self._current_emp is None:
            return
        sel = self.tree.focus()
        if not sel or not sel.startswith("day::"):
            self.banner.show("Pick a day row first.", kind="warning", auto_clear_ms=3000)
            return
        log_date = sel.split("::", 1)[1]
        existing = next(
            (
                o for o in self.db.get_overrides_in_range(
                    self._current_emp.code, date.fromisoformat(log_date), date.fromisoformat(log_date)
                )
            ),
            None,
        )
        dlg = OverrideDialog(self, self._current_emp.full_name, log_date, existing)
        self.wait_window(dlg)
        if dlg.result is not None:
            self.db.upsert_override(
                self._current_emp.code,
                log_date,
                sick_hrs=dlg.result["sick"],
                holiday_hrs=dlg.result["holiday"],
                vacation_hrs=dlg.result["vacation"],
                notes=dlg.result["notes"],
            )
            self.security.audit("override", f"{self._current_emp.code} {log_date}")
            self._reload_table()

    # -------------------------------------------------------------- export
    def _export_excel(self) -> Optional[Path]:
        if self._current_emp is None:
            self.banner.show("No employee selected.", kind="error", auto_clear_ms=3000)
            return None
        default_name = default_export_filename(self._current_emp, self._week_start)
        out = filedialog.asksaveasfilename(
            initialdir=str(config.EXPORTS_DIR),
            initialfile=default_name,
            defaultextension=".xlsx",
            filetypes=[("Excel Workbook", "*.xlsx")],
            title="Save timesheet",
        )
        if not out:
            return None
        path = Path(out)
        try:
            written, grand = export_biweekly_timesheet(
                self.db, self._current_emp, self._week_start, path
            )
        except Exception as exc:
            self.banner.show(f"Export failed: {exc}", kind="error", auto_clear_ms=5000)
            return None
        self.security.audit("export_excel", f"{self._current_emp.code} -> {written.name}")
        self.banner.show(
            f"Saved {written.name}  ·  Grand Total ${grand:,.2f}",
            kind="success",
            auto_clear_ms=6000,
        )
        return written

    def _export_zip(self) -> None:
        if self._current_emp is None:
            self.banner.show("No employee selected.", kind="error", auto_clear_ms=3000)
            return
        # Build the Excel into a temp path under exports/, then encrypt into ZIP.
        tmp_xlsx = config.EXPORTS_DIR / f".tmp_{default_export_filename(self._current_emp, self._week_start)}"
        try:
            export_biweekly_timesheet(self.db, self._current_emp, self._week_start, tmp_xlsx)
        except Exception as exc:
            self.banner.show(f"Export failed: {exc}", kind="error", auto_clear_ms=5000)
            return

        dlg = PasswordDialog(self, "Set ZIP password",
                             "The exported ZIP will be encrypted with AES-256.")
        self.wait_window(dlg)
        if not dlg.password:
            tmp_xlsx.unlink(missing_ok=True)
            return

        out_zip = filedialog.asksaveasfilename(
            initialdir=str(config.EXPORTS_DIR),
            initialfile=tmp_xlsx.with_suffix(".zip").name.replace(".tmp_", ""),
            defaultextension=".zip",
            filetypes=[("Encrypted ZIP", "*.zip")],
            title="Save encrypted timesheet",
        )
        if not out_zip:
            tmp_xlsx.unlink(missing_ok=True)
            return

        try:
            with pyzipper.AESZipFile(
                out_zip, "w", compression=pyzipper.ZIP_LZMA, encryption=pyzipper.WZ_AES,
            ) as zf:
                zf.setpassword(dlg.password.encode("utf-8"))
                zf.write(tmp_xlsx, arcname=tmp_xlsx.name.replace(".tmp_", ""))
        except Exception as exc:
            self.banner.show(f"Encryption failed: {exc}", kind="error", auto_clear_ms=5000)
            return
        finally:
            tmp_xlsx.unlink(missing_ok=True)

        self.security.audit("export_zip", f"{self._current_emp.code} -> {Path(out_zip).name}")
        self.banner.show(f"Encrypted ZIP saved: {Path(out_zip).name}", kind="success", auto_clear_ms=6000)


# ---------------------------------------------------------------------------
# Override dialog (sick / holiday / vacation hours per day)
# ---------------------------------------------------------------------------
class OverrideDialog(ctk.CTkToplevel):
    def __init__(
        self,
        master,
        employee_name: str,
        log_date: str,
        existing: Optional[DayOverride],
    ) -> None:
        super().__init__(master)
        self.title("Edit day")
        self.geometry("420x420")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        self.result: Optional[Dict] = None

        ctk.CTkLabel(self, text=employee_name, font=ctk.CTkFont(size=15, weight="bold")).pack(
            pady=(20, 0), padx=20, anchor="w"
        )
        ctk.CTkLabel(self, text=log_date).pack(padx=20, anchor="w")

        self.entries: Dict[str, ctk.CTkEntry] = {}

        def add(key: str, label: str, default: float) -> None:
            ctk.CTkLabel(self, text=label).pack(padx=20, pady=(12, 0), anchor="w")
            e = ctk.CTkEntry(self, height=34)
            e.insert(0, f"{default:.2f}")
            e.pack(padx=20, fill="x")
            self.entries[key] = e

        add("sick", "Sick hours", existing.sick_hrs if existing else 0.0)
        add("holiday", "Holiday hours", existing.holiday_hrs if existing else 0.0)
        add("vacation", "Vacation hours", existing.vacation_hrs if existing else 0.0)

        ctk.CTkLabel(self, text="Notes").pack(padx=20, pady=(12, 0), anchor="w")
        self.notes = ctk.CTkEntry(self, height=34)
        self.notes.insert(0, existing.notes if existing else "")
        self.notes.pack(padx=20, fill="x")

        self.error = ctk.CTkLabel(self, text="", text_color="#d97757")
        self.error.pack(pady=(8, 0))

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.pack(side="bottom", pady=14)
        ctk.CTkButton(btns, text="Cancel", width=110, command=self.destroy).pack(side="left", padx=8)
        ctk.CTkButton(
            btns, text="Save", width=110, command=self._save,
            font=ctk.CTkFont(weight="bold"),
        ).pack(side="left", padx=8)

    def _save(self) -> None:
        try:
            self.result = {
                "sick": float(self.entries["sick"].get() or "0"),
                "holiday": float(self.entries["holiday"].get() or "0"),
                "vacation": float(self.entries["vacation"].get() or "0"),
                "notes": self.notes.get().strip(),
            }
            self.destroy()
        except Exception as exc:
            self.error.configure(text=f"Invalid: {exc}")


# ---------------------------------------------------------------------------
# Password dialog (used for encrypted ZIP export)
# ---------------------------------------------------------------------------
class PasswordDialog(ctk.CTkToplevel):
    def __init__(self, master, title: str, message: str) -> None:
        super().__init__(master)
        self.title(title)
        self.geometry("420x260")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        self.password: Optional[str] = None

        ctk.CTkLabel(self, text=title, font=ctk.CTkFont(size=15, weight="bold")).pack(
            pady=(20, 4), padx=20, anchor="w"
        )
        ctk.CTkLabel(self, text=message, wraplength=380, justify="left").pack(
            padx=20, anchor="w"
        )
        self.e1 = ctk.CTkEntry(self, height=36, show="•", placeholder_text="Password")
        self.e1.pack(padx=20, pady=(14, 4), fill="x")
        self.e2 = ctk.CTkEntry(self, height=36, show="•", placeholder_text="Confirm password")
        self.e2.pack(padx=20, pady=(0, 4), fill="x")
        self.error = ctk.CTkLabel(self, text="", text_color="#d97757")
        self.error.pack(pady=(2, 0))

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.pack(side="bottom", pady=14)
        ctk.CTkButton(btns, text="Cancel", width=110, command=self.destroy).pack(side="left", padx=8)
        ctk.CTkButton(btns, text="OK", width=110, command=self._ok,
                      font=ctk.CTkFont(weight="bold")).pack(side="left", padx=8)

    def _ok(self) -> None:
        p1 = self.e1.get()
        p2 = self.e2.get()
        if len(p1) < 4:
            self.error.configure(text="Password must be at least 4 characters.")
            return
        if p1 != p2:
            self.error.configure(text="Passwords do not match.")
            return
        self.password = p1
        self.destroy()
