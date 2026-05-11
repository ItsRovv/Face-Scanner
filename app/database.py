"""Local SQLite database (offline source of truth) + MySQL helpers.

Tables
------
employees       master employee records
time_logs       individual punches (clock-in / clock-out pairs)
day_overrides   admin overrides for sick / holiday / vacation hours per day
settings        key/value settings (e.g. last sync timestamp)

All writes happen locally first; ``app.sync.SyncManager`` pushes new rows to
MySQL on demand.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

import config


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------
@dataclass
class Employee:
    id: int
    code: str
    full_name: str
    manager_name: str
    hourly_rate: float
    overtime_rate: float
    sick_rate: float
    holiday_rate: float
    vacation_rate: float
    label_id: int
    active: int
    created_at: str


@dataclass
class TimeLog:
    id: int
    employee_code: str
    log_date: str
    clock_in: Optional[str]
    clock_out: Optional[str]
    log_type: str
    notes: str
    synced: int
    created_at: str = ""


@dataclass
class DayOverride:
    id: int
    employee_code: str
    log_date: str
    sick_hrs: float
    holiday_hrs: float
    vacation_hrs: float
    notes: str


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS employees (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    code          TEXT UNIQUE NOT NULL,
    full_name     TEXT NOT NULL,
    manager_name  TEXT NOT NULL DEFAULT '',
    hourly_rate   REAL NOT NULL DEFAULT 15.0,
    overtime_rate REAL NOT NULL DEFAULT 22.5,
    sick_rate     REAL NOT NULL DEFAULT 15.0,
    holiday_rate  REAL NOT NULL DEFAULT 15.0,
    vacation_rate REAL NOT NULL DEFAULT 15.0,
    label_id      INTEGER UNIQUE NOT NULL,
    active        INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS time_logs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_code  TEXT NOT NULL,
    log_date       TEXT NOT NULL,
    clock_in       TEXT,
    clock_out      TEXT,
    log_type       TEXT NOT NULL DEFAULT 'regular',
    notes          TEXT NOT NULL DEFAULT '',
    synced         INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (employee_code) REFERENCES employees(code) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_time_logs_emp_date ON time_logs(employee_code, log_date);

CREATE TABLE IF NOT EXISTS day_overrides (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_code  TEXT NOT NULL,
    log_date       TEXT NOT NULL,
    sick_hrs       REAL NOT NULL DEFAULT 0,
    holiday_hrs    REAL NOT NULL DEFAULT 0,
    vacation_hrs   REAL NOT NULL DEFAULT 0,
    notes          TEXT NOT NULL DEFAULT '',
    synced         INTEGER NOT NULL DEFAULT 0,
    UNIQUE(employee_code, log_date),
    FOREIGN KEY (employee_code) REFERENCES employees(code) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


# ---------------------------------------------------------------------------
# Database wrapper
# ---------------------------------------------------------------------------
class LocalDB:
    """Thin wrapper around a single SQLite file."""

    def __init__(self, path: Path = config.LOCAL_DB_PATH) -> None:
        self.path = path
        self._init_schema()

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    # ------------------------------------------------------------- employees
    def list_employees(self, include_inactive: bool = False) -> List[Employee]:
        sql = "SELECT * FROM employees"
        if not include_inactive:
            sql += " WHERE active = 1"
        sql += " ORDER BY full_name COLLATE NOCASE"
        with self.connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [Employee(**dict(r)) for r in rows]

    def get_employee_by_code(self, code: str) -> Optional[Employee]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM employees WHERE code = ?", (code,)).fetchone()
        return Employee(**dict(row)) if row else None

    def get_employee_by_label(self, label_id: int) -> Optional[Employee]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM employees WHERE label_id = ?", (label_id,)
            ).fetchone()
        return Employee(**dict(row)) if row else None

    def next_label_id(self) -> int:
        with self.connect() as conn:
            row = conn.execute("SELECT COALESCE(MAX(label_id), 0) + 1 AS next FROM employees").fetchone()
        return int(row["next"])

    def add_employee(
        self,
        code: str,
        full_name: str,
        manager_name: str = "",
        hourly_rate: float = config.DEFAULT_HOURLY_RATE,
        overtime_rate: float = config.DEFAULT_OVERTIME_RATE,
        sick_rate: float = config.DEFAULT_SICK_RATE,
        holiday_rate: float = config.DEFAULT_HOLIDAY_RATE,
        vacation_rate: float = config.DEFAULT_VACATION_RATE,
    ) -> Employee:
        label_id = self.next_label_id()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO employees (code, full_name, manager_name, hourly_rate,
                    overtime_rate, sick_rate, holiday_rate, vacation_rate, label_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    code,
                    full_name,
                    manager_name,
                    hourly_rate,
                    overtime_rate,
                    sick_rate,
                    holiday_rate,
                    vacation_rate,
                    label_id,
                ),
            )
        emp = self.get_employee_by_code(code)
        assert emp is not None
        return emp

    def update_employee(self, code: str, **fields) -> None:
        if not fields:
            return
        keys = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [code]
        with self.connect() as conn:
            conn.execute(f"UPDATE employees SET {keys} WHERE code = ?", values)

    def set_employee_active(self, code: str, active: bool) -> None:
        self.update_employee(code, active=1 if active else 0)

    def delete_employee(self, code: str) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM employees WHERE code = ?", (code,))

    # ------------------------------------------------------------ time_logs
    def get_open_log(self, employee_code: str) -> Optional[TimeLog]:
        """Return the most recent log row that has clock_in but no clock_out."""
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM time_logs
                WHERE employee_code = ? AND clock_out IS NULL
                ORDER BY clock_in DESC LIMIT 1
                """,
                (employee_code,),
            ).fetchone()
        return TimeLog(**dict(row)) if row else None

    def last_log(self, employee_code: str) -> Optional[TimeLog]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM time_logs
                WHERE employee_code = ?
                ORDER BY COALESCE(clock_out, clock_in) DESC LIMIT 1
                """,
                (employee_code,),
            ).fetchone()
        return TimeLog(**dict(row)) if row else None

    def clock(self, employee_code: str, when: datetime) -> Tuple[str, TimeLog]:
        """Toggle clock-in/clock-out for an employee.

        Returns the action performed ("IN" or "OUT") and the affected log row.
        """
        ts = when.strftime("%Y-%m-%d %H:%M:%S")
        log_date = when.strftime("%Y-%m-%d")
        open_log = self.get_open_log(employee_code)
        with self.connect() as conn:
            if open_log is None:
                cur = conn.execute(
                    """
                    INSERT INTO time_logs (employee_code, log_date, clock_in)
                    VALUES (?, ?, ?)
                    """,
                    (employee_code, log_date, ts),
                )
                new_id = cur.lastrowid
                row = conn.execute("SELECT * FROM time_logs WHERE id = ?", (new_id,)).fetchone()
                return "IN", TimeLog(**dict(row))

            conn.execute(
                "UPDATE time_logs SET clock_out = ?, synced = 0 WHERE id = ?",
                (ts, open_log.id),
            )
            row = conn.execute("SELECT * FROM time_logs WHERE id = ?", (open_log.id,)).fetchone()
            return "OUT", TimeLog(**dict(row))

    def list_logs_in_range(
        self,
        employee_code: str,
        start: date,
        end: date,
    ) -> List[TimeLog]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM time_logs
                WHERE employee_code = ?
                  AND log_date BETWEEN ? AND ?
                ORDER BY log_date, COALESCE(clock_in, clock_out)
                """,
                (employee_code, start.isoformat(), end.isoformat()),
            ).fetchall()
        return [TimeLog(**dict(r)) for r in rows]

    def update_log(self, log_id: int, **fields) -> None:
        if not fields:
            return
        fields["synced"] = 0
        keys = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [log_id]
        with self.connect() as conn:
            conn.execute(f"UPDATE time_logs SET {keys} WHERE id = ?", values)

    def delete_log(self, log_id: int) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM time_logs WHERE id = ?", (log_id,))

    def unsynced_logs(self) -> List[TimeLog]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM time_logs WHERE synced = 0").fetchall()
        return [TimeLog(**dict(r)) for r in rows]

    def mark_logs_synced(self, ids: Iterable[int]) -> None:
        ids = list(ids)
        if not ids:
            return
        placeholders = ",".join("?" * len(ids))
        with self.connect() as conn:
            conn.execute(
                f"UPDATE time_logs SET synced = 1 WHERE id IN ({placeholders})", ids
            )

    # --------------------------------------------------------- day overrides
    def get_overrides_in_range(
        self, employee_code: str, start: date, end: date
    ) -> List[DayOverride]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, employee_code, log_date, sick_hrs, holiday_hrs,
                       vacation_hrs, notes
                FROM day_overrides
                WHERE employee_code = ? AND log_date BETWEEN ? AND ?
                """,
                (employee_code, start.isoformat(), end.isoformat()),
            ).fetchall()
        return [DayOverride(**dict(r)) for r in rows]

    def upsert_override(
        self,
        employee_code: str,
        log_date: str,
        sick_hrs: float = 0.0,
        holiday_hrs: float = 0.0,
        vacation_hrs: float = 0.0,
        notes: str = "",
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO day_overrides (employee_code, log_date, sick_hrs,
                    holiday_hrs, vacation_hrs, notes, synced)
                VALUES (?, ?, ?, ?, ?, ?, 0)
                ON CONFLICT(employee_code, log_date) DO UPDATE SET
                    sick_hrs = excluded.sick_hrs,
                    holiday_hrs = excluded.holiday_hrs,
                    vacation_hrs = excluded.vacation_hrs,
                    notes = excluded.notes,
                    synced = 0
                """,
                (
                    employee_code,
                    log_date,
                    sick_hrs,
                    holiday_hrs,
                    vacation_hrs,
                    notes,
                ),
            )

    def unsynced_overrides(self) -> List[DayOverride]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, employee_code, log_date, sick_hrs, holiday_hrs,
                       vacation_hrs, notes
                FROM day_overrides WHERE synced = 0
                """
            ).fetchall()
        return [DayOverride(**dict(r)) for r in rows]

    def mark_overrides_synced(self, ids: Iterable[int]) -> None:
        ids = list(ids)
        if not ids:
            return
        placeholders = ",".join("?" * len(ids))
        with self.connect() as conn:
            conn.execute(
                f"UPDATE day_overrides SET synced = 1 WHERE id IN ({placeholders})",
                ids,
            )

    # --------------------------------------------------------------- settings
    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )


# ---------------------------------------------------------------------------
# Helpers for biweekly windows and aggregation
# ---------------------------------------------------------------------------
def biweekly_range(start: date) -> Tuple[date, date]:
    """Return (start, end) for the 14-day window beginning on ``start``."""
    return start, start + timedelta(days=13)


def monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())
