# Face Scanner Time Tracker

A **desktop application** that automatically clocks employees in and out using
face recognition. It produces biweekly Employee Time Sheets that match the
Vertex42 layout (Time In/Out × 3 periods, Regular, Overtime, Sick, Holiday,
Vacation, Total Pay, Grand Total Pay) and stores everything locally first - with
an optional one-click push to an online **MySQL** database.

> Single-employee timesheet only. There is **no company name** field anywhere -
> the workbook header is just *Employee Name / Manager Name / Week Starting*,
> exactly as you requested.

---

## Highlights

- **Native desktop UI** built with CustomTkinter (dark theme, smooth animations).
- **OpenCV LBPH** face recognition - works on Windows out-of-the-box (no `dlib`
  / Visual C++ Build Tools nightmare).
- **Local-first SQLite** database; never loses a punch even when offline.
- **One-click MySQL sync** for centralized reporting.
- **Excel export** styled like the reference template (`Biweekly Employee Time
  Sheet`).
- **Encrypted ZIP export** (AES-256, password-protected) for sharing
  timesheets safely.
- **Defense-in-depth security**:
  - Admin password hashed with `bcrypt`.
  - 256-bit master key derived with PBKDF2-HMAC-SHA256 (200k iterations).
  - All face training samples encrypted at rest with Fernet (AES-128 + HMAC).
  - Face data **never** leaves the device - sync only pushes time records.
  - Auto-lock after 15 minutes of inactivity.
  - Tamper-evident audit log of every admin action and clock event.

---

## Requirements

- **Python 3.10+** (3.11 / 3.12 work great).
- A working **webcam**.
- Windows 10 / 11 recommended (the app uses DirectShow for fast camera startup).
- Optional: **MySQL 8.x** if you want online sync.

---

## Install

```powershell
# in this folder
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If installing on Linux / macOS, replace the activation line with
`source .venv/bin/activate`.

> `opencv-contrib-python` (not `opencv-python`) is required for the LBPH
> recognizer. They must not be installed at the same time.

---

## Run

```powershell
python main.py
```

### First run

1. The app launches into the **Create Admin Account** screen.
2. Pick a strong password (≥ 8 chars) - **this password protects every face**
   sample on the machine and cannot be recovered.
3. After signing in you'll see the sidebar with **Clock In/Out**, **Employees**,
   **Time Sheet**, **Sync**, and **Settings**.

### Enrolling an employee

1. Open **Employees** → **Add Employee**.
2. Fill in code, full name, manager, and pay rates (Regular / OT / Sick /
   Holiday / Vacation per hour).
3. The capture window opens automatically. Auto-capture is on by default - just
   look at the camera and slowly turn your head while 30 samples are taken.
4. Press **Done**. The face model retrains automatically.

### Clocking in / out

1. Open **Clock In/Out** → **Start Scanning**.
2. Look at the camera. The first match toggles the employee's clock state
   (`IN` if no open punch, `OUT` otherwise) and writes it to SQLite.
3. A 60-second cooldown prevents accidental double punches.
4. Recent activity is shown live in the side panel.

### Viewing & exporting timesheets

1. Open **Time Sheet**, choose an employee and week start (defaults to the
   current Monday).
2. Use `<` / `>` to move by 14-day windows.
3. Double-click any day to add **Sick / Holiday / Vacation** hours and notes
   (these flow into the workbook).
4. Click **Export to Excel** for a normal `.xlsx`, or **Export Encrypted ZIP**
   for an AES-256 password-protected ZIP that's safe to email.

---

## MySQL sync setup

1. Copy `.env.example` to `.env`:
   ```powershell
   copy .env.example .env
   ```
2. Fill in your MySQL credentials:
   ```env
   MYSQL_HOST=localhost
   MYSQL_PORT=3306
   MYSQL_USER=facescanner
   MYSQL_PASSWORD=********
   MYSQL_DATABASE=facescanner
   ```
3. Make sure the database exists, then in the app open **Sync** →
   **Test Connection**. The schema is created automatically on first sync.

The remote schema:

```sql
CREATE TABLE employees (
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
);

CREATE TABLE time_logs (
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
    FOREIGN KEY (employee_code) REFERENCES employees(code) ON DELETE CASCADE
);

CREATE TABLE day_overrides (
    local_id       INT NOT NULL,
    employee_code  VARCHAR(64) NOT NULL,
    log_date       DATE NOT NULL,
    sick_hrs       DECIMAL(6, 2) NOT NULL DEFAULT 0,
    holiday_hrs    DECIMAL(6, 2) NOT NULL DEFAULT 0,
    vacation_hrs   DECIMAL(6, 2) NOT NULL DEFAULT 0,
    notes          TEXT,
    synced_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (local_id, employee_code),
    FOREIGN KEY (employee_code) REFERENCES employees(code) ON DELETE CASCADE
);
```

Sync is incremental - rows are marked `synced=1` after a successful push and
are not re-uploaded.

---

## Folder layout (created at first run)

```
data/
  app.db              SQLite (employees, time logs, overrides)
  secrets.json        bcrypt hash + AES-encrypted master key
  faces/<code>/       Encrypted face samples (cannot be opened without admin pw)
  models/lbph.yml     Trained LBPH face recognizer
  exports/            Excel & encrypted ZIP exports
  logs/audit.log      Tamper-evident audit log
```

Anything inside `data/` is **gitignored** - never commit it.

---

## Packaging into a single .exe (optional)

```powershell
pip install pyinstaller
pyinstaller --noconsole --name "FaceScanner" --onefile main.py
```

The first launch from the EXE will recreate `data/` next to the executable.

---

## Security model in plain English

| Threat                                         | Mitigation                                                                 |
|------------------------------------------------|----------------------------------------------------------------------------|
| Stolen laptop, attacker reads `data/`          | Face samples are AES-encrypted; admin password is bcrypt-hashed.           |
| Random co-worker opens the app                 | Admin password gate + 15-minute idle auto-lock.                            |
| Curious co-worker sniffs the audit log         | Audit lines are timestamped and append-only; alteration is obvious.        |
| Manager wants to email a timesheet privately   | Use **Export Encrypted ZIP** (AES-256, separate password from admin).      |
| Network sniffer between client and MySQL       | Use a TLS-enabled MySQL connection (set `MYSQL_SSL_CA` etc.).              |
| Lost admin password                            | **Cannot be recovered** - the master key is not stored in plaintext anywhere. Re-init by deleting `data/secrets.json` and `data/faces/`. |

---

## Tunable settings

Open `config.py`:

| Constant                       | Meaning                                              |
|--------------------------------|------------------------------------------------------|
| `FACE_CONFIDENCE_THRESHOLD`    | LBPH distance cutoff (lower = stricter, default 65). |
| `FACE_SAMPLES_COUNT`           | Samples captured per employee (default 30).          |
| `SCAN_COOLDOWN_SECONDS`        | Min seconds between IN/OUT for one employee (60).    |
| `REGULAR_HOURS_PER_DAY`        | Cutoff for OT (default 8).                           |
| `SESSION_TIMEOUT_MINUTES`      | Idle auto-lock (default 15).                         |

---

## License

Built for in-house use. No warranty - you are responsible for the privacy
implications of capturing biometric data and for keeping the admin password
safe.
