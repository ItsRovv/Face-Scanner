"""Push local rows to a MySQL database for centralized timesheet storage.

* MySQL credentials are loaded from the project's ``.env`` file.
* Schema is auto-created on first sync.
* Only **time** and **override** data are pushed - face training samples never
  leave the local machine.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

from dotenv import load_dotenv

import config
from app.database import LocalDB


@dataclass
class SyncResult:
    employees: int = 0
    time_logs: int = 0
    overrides: int = 0
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None

    def summary(self) -> str:
        if not self.ok:
            return f"Sync failed: {self.error}"
        return (
            f"Synced {self.employees} employees, "
            f"{self.time_logs} time logs, "
            f"{self.overrides} overrides."
        )


REMOTE_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS employees (
        code           VARCHAR(64) PRIMARY KEY,
        full_name      VARCHAR(255) NOT NULL,
        manager_name   VARCHAR(255) NOT NULL DEFAULT '',
        hourly_rate    DECIMAL(10, 2) NOT NULL DEFAULT 15.00,
        overtime_rate  DECIMAL(10, 2) NOT NULL DEFAULT 22.50,
        sick_rate      DECIMAL(10, 2) NOT NULL DEFAULT 15.00,
        holiday_rate   DECIMAL(10, 2) NOT NULL DEFAULT 15.00,
        vacation_rate  DECIMAL(10, 2) NOT NULL DEFAULT 15.00,
        active         TINYINT NOT NULL DEFAULT 1,
        created_at     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS time_logs (
        local_id       INT NOT NULL,
        employee_code  VARCHAR(64) NOT NULL,
        log_date       DATE NOT NULL,
        clock_in       DATETIME NULL,
        clock_out      DATETIME NULL,
        log_type       VARCHAR(20) NOT NULL DEFAULT 'regular',
        notes          TEXT,
        synced_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (local_id, employee_code),
        INDEX idx_emp_date (employee_code, log_date),
        FOREIGN KEY (employee_code) REFERENCES employees(code)
            ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS day_overrides (
        local_id       INT NOT NULL,
        employee_code  VARCHAR(64) NOT NULL,
        log_date       DATE NOT NULL,
        sick_hrs       DECIMAL(6, 2) NOT NULL DEFAULT 0,
        holiday_hrs    DECIMAL(6, 2) NOT NULL DEFAULT 0,
        vacation_hrs   DECIMAL(6, 2) NOT NULL DEFAULT 0,
        notes          TEXT,
        synced_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (local_id, employee_code),
        FOREIGN KEY (employee_code) REFERENCES employees(code)
            ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
]


class SyncManager:
    def __init__(self, db: LocalDB, env_path: Path = config.ENV_PATH) -> None:
        self.db = db
        self.env_path = env_path

    def _load_env(self) -> dict:
        if self.env_path.exists():
            # utf-8-sig auto-strips a UTF-8 BOM if a user edited .env in
            # Notepad, which would otherwise corrupt the first key name.
            load_dotenv(self.env_path, override=True, encoding="utf-8-sig")
        return {
            "host": os.getenv("MYSQL_HOST"),
            "port": int(os.getenv("MYSQL_PORT", "3306")),
            "user": os.getenv("MYSQL_USER"),
            "password": os.getenv("MYSQL_PASSWORD", ""),
            "database": os.getenv("MYSQL_DATABASE"),
        }

    def is_configured(self) -> bool:
        env = self._load_env()
        return all([env["host"], env["user"], env["database"]])

    # -------------------------------------------------------- connection
    def _connect(self):
        # Imported lazily so the rest of the app works without mysql installed
        import mysql.connector  # type: ignore

        env = self._load_env()
        if not all([env["host"], env["user"], env["database"]]):
            raise RuntimeError(
                "MySQL is not configured. Create a .env file with "
                "MYSQL_HOST, MYSQL_USER, MYSQL_DATABASE."
            )
        return mysql.connector.connect(
            host=env["host"],
            port=env["port"],
            user=env["user"],
            password=env["password"],
            database=env["database"],
            autocommit=False,
        )

    def test_connection(self) -> Tuple[bool, str]:
        try:
            conn = self._connect()
            try:
                cur = conn.cursor()
                cur.execute("SELECT 1")
                cur.fetchone()
                cur.close()
            finally:
                conn.close()
            return True, "Connection OK."
        except Exception as exc:  # pragma: no cover - depends on env
            return False, str(exc)

    def _ensure_schema(self, cursor) -> None:
        for stmt in REMOTE_SCHEMA:
            cursor.execute(stmt)

    # ---------------------------------------------------------- push
    def push(self) -> SyncResult:
        result = SyncResult()
        try:
            conn = self._connect()
        except Exception as exc:
            result.error = str(exc)
            return result

        try:
            cur = conn.cursor()
            self._ensure_schema(cur)

            # Employees - upsert all (idempotent)
            for emp in self.db.list_employees(include_inactive=True):
                cur.execute(
                    """
                    INSERT INTO employees (code, full_name, manager_name,
                        hourly_rate, overtime_rate, sick_rate, holiday_rate,
                        vacation_rate, active)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        full_name=VALUES(full_name),
                        manager_name=VALUES(manager_name),
                        hourly_rate=VALUES(hourly_rate),
                        overtime_rate=VALUES(overtime_rate),
                        sick_rate=VALUES(sick_rate),
                        holiday_rate=VALUES(holiday_rate),
                        vacation_rate=VALUES(vacation_rate),
                        active=VALUES(active)
                    """,
                    (
                        emp.code,
                        emp.full_name,
                        emp.manager_name,
                        emp.hourly_rate,
                        emp.overtime_rate,
                        emp.sick_rate,
                        emp.holiday_rate,
                        emp.vacation_rate,
                        emp.active,
                    ),
                )
                result.employees += 1

            # Time logs - only push unsynced
            log_ids: list[int] = []
            for log in self.db.unsynced_logs():
                cur.execute(
                    """
                    INSERT INTO time_logs (local_id, employee_code, log_date,
                        clock_in, clock_out, log_type, notes)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        clock_in=VALUES(clock_in),
                        clock_out=VALUES(clock_out),
                        log_type=VALUES(log_type),
                        notes=VALUES(notes),
                        synced_at=CURRENT_TIMESTAMP
                    """,
                    (
                        log.id,
                        log.employee_code,
                        log.log_date,
                        log.clock_in,
                        log.clock_out,
                        log.log_type,
                        log.notes,
                    ),
                )
                log_ids.append(log.id)
            result.time_logs = len(log_ids)

            # Overrides
            ov_ids: list[int] = []
            for ov in self.db.unsynced_overrides():
                cur.execute(
                    """
                    INSERT INTO day_overrides (local_id, employee_code, log_date,
                        sick_hrs, holiday_hrs, vacation_hrs, notes)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        sick_hrs=VALUES(sick_hrs),
                        holiday_hrs=VALUES(holiday_hrs),
                        vacation_hrs=VALUES(vacation_hrs),
                        notes=VALUES(notes),
                        synced_at=CURRENT_TIMESTAMP
                    """,
                    (
                        ov.id,
                        ov.employee_code,
                        ov.log_date,
                        ov.sick_hrs,
                        ov.holiday_hrs,
                        ov.vacation_hrs,
                        ov.notes,
                    ),
                )
                ov_ids.append(ov.id)
            result.overrides = len(ov_ids)

            conn.commit()
            cur.close()

            # Mark synced locally
            self.db.mark_logs_synced(log_ids)
            self.db.mark_overrides_synced(ov_ids)
        except Exception as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            result.error = str(exc)
        finally:
            try:
                conn.close()
            except Exception:
                pass

        return result
