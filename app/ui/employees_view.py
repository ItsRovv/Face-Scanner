"""Employees view: register, list, edit, capture face samples, train model."""
from __future__ import annotations

import time
from typing import Callable, Dict, List, Optional

import customtkinter as ctk
import cv2
from PIL import Image, ImageTk

import config
from app.database import Employee, LocalDB
from app.face_engine import FaceEngine
from app.security import SecurityManager
from app.ui.components import CameraStream, StatusBanner, confirm


CANVAS_W = 480
CANVAS_H = 360


class EmployeesView(ctk.CTkFrame):
    def __init__(
        self,
        master,
        db: LocalDB,
        engine: FaceEngine,
        security: SecurityManager,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self.db = db
        self.engine = engine
        self.security = security

        self._build_ui()

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(
            self,
            text="Employees",
            font=ctk.CTkFont(size=22, weight="bold"),
        ).grid(row=0, column=0, sticky="w", padx=24, pady=(20, 6))

        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 8))
        toolbar.grid_columnconfigure(2, weight=1)

        ctk.CTkButton(
            toolbar, text="Add Employee", command=self._open_register, height=36, width=160,
        ).grid(row=0, column=0, padx=(0, 8))
        ctk.CTkButton(
            toolbar,
            text="Retrain Face Model",
            command=self._retrain,
            fg_color="#444",
            hover_color="#333",
            height=36,
            width=180,
        ).grid(row=0, column=1, padx=(0, 8))

        self.banner = StatusBanner(toolbar)
        self.banner.grid(row=0, column=2, padx=(8, 0), sticky="ew")

        # ---- list
        self.list_frame = ctk.CTkScrollableFrame(self, corner_radius=12)
        self.list_frame.grid(row=2, column=0, sticky="nsew", padx=24, pady=(8, 24))
        self.list_frame.grid_columnconfigure(0, weight=1)

    def on_show(self) -> None:
        self._refresh_list()

    def on_hide(self) -> None:
        pass

    # ------------------------------------------------------------------ list
    def _refresh_list(self) -> None:
        for w in self.list_frame.winfo_children():
            w.destroy()

        employees = self.db.list_employees(include_inactive=True)
        if not employees:
            ctk.CTkLabel(
                self.list_frame,
                text="No employees yet.  Click 'Add Employee' to enroll the first one.",
                font=ctk.CTkFont(size=14),
                text_color=("#444", "#aaa"),
            ).grid(row=0, column=0, padx=24, pady=24, sticky="w")
            return

        # Header
        header = ctk.CTkFrame(self.list_frame, fg_color=("#dee2e6", "#22262b"))
        header.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        for col, w in enumerate((1, 2, 2, 1, 1, 1, 2)):
            header.grid_columnconfigure(col, weight=w)
        labels = ["Code", "Full Name", "Manager", "Rate /Hr", "OT Rate", "Status", "Actions"]
        for col, text in enumerate(labels):
            ctk.CTkLabel(
                header, text=text, font=ctk.CTkFont(size=12, weight="bold"),
            ).grid(row=0, column=col, padx=10, pady=10, sticky="w")

        for idx, emp in enumerate(employees, start=1):
            row = ctk.CTkFrame(self.list_frame, fg_color=("#ffffff", "#2a2d31"), corner_radius=8)
            row.grid(row=idx, column=0, sticky="ew", pady=2)
            for col, w in enumerate((1, 2, 2, 1, 1, 1, 2)):
                row.grid_columnconfigure(col, weight=w)

            ctk.CTkLabel(row, text=emp.code).grid(row=0, column=0, padx=10, pady=10, sticky="w")
            ctk.CTkLabel(row, text=emp.full_name).grid(row=0, column=1, padx=10, sticky="w")
            ctk.CTkLabel(row, text=emp.manager_name or "-").grid(row=0, column=2, padx=10, sticky="w")
            ctk.CTkLabel(row, text=f"{emp.hourly_rate:.2f}").grid(row=0, column=3, padx=10, sticky="w")
            ctk.CTkLabel(row, text=f"{emp.overtime_rate:.2f}").grid(row=0, column=4, padx=10, sticky="w")
            status_text = "Active" if emp.active else "Inactive"
            status_color = "#0B6623" if emp.active else "#a02020"
            ctk.CTkLabel(row, text=status_text, text_color=status_color).grid(
                row=0, column=5, padx=10, sticky="w"
            )

            actions = ctk.CTkFrame(row, fg_color="transparent")
            actions.grid(row=0, column=6, padx=6, pady=6, sticky="ew")
            ctk.CTkButton(
                actions, text="Edit", width=60, height=28, command=lambda e=emp: self._open_edit(e),
            ).pack(side="left", padx=2)
            ctk.CTkButton(
                actions,
                text="Recapture",
                width=90,
                height=28,
                fg_color="#444",
                hover_color="#333",
                command=lambda e=emp: self._open_capture(e),
            ).pack(side="left", padx=2)
            toggle_text = "Disable" if emp.active else "Enable"
            ctk.CTkButton(
                actions,
                text=toggle_text,
                width=70,
                height=28,
                fg_color="#444",
                hover_color="#333",
                command=lambda e=emp: self._toggle_active(e),
            ).pack(side="left", padx=2)
            ctk.CTkButton(
                actions,
                text="Delete",
                width=60,
                height=28,
                fg_color="#a02020",
                hover_color="#7a1818",
                command=lambda e=emp: self._delete(e),
            ).pack(side="left", padx=2)

    # ------------------------------------------------------- registration
    def _open_register(self) -> None:
        dlg = EmployeeFormDialog(self, title="Add Employee")
        self.wait_window(dlg)
        if not dlg.result:
            return
        data = dlg.result
        try:
            emp = self.db.add_employee(
                code=data["code"],
                full_name=data["full_name"],
                manager_name=data["manager_name"],
                hourly_rate=data["hourly_rate"],
                overtime_rate=data["overtime_rate"],
                sick_rate=data["sick_rate"],
                holiday_rate=data["holiday_rate"],
                vacation_rate=data["vacation_rate"],
            )
        except Exception as exc:
            self.banner.show(f"Could not add: {exc}", kind="error", auto_clear_ms=5000)
            self._refresh_list()
            return
        self.security.audit("employee_add", f"{emp.code} {emp.full_name}")
        self._refresh_list()
        self._open_capture(emp)

    def _open_edit(self, emp: Employee) -> None:
        dlg = EmployeeFormDialog(self, title="Edit Employee", existing=emp)
        self.wait_window(dlg)
        if not dlg.result:
            return
        data = dlg.result
        try:
            self.db.update_employee(
                emp.code,
                full_name=data["full_name"],
                manager_name=data["manager_name"],
                hourly_rate=data["hourly_rate"],
                overtime_rate=data["overtime_rate"],
                sick_rate=data["sick_rate"],
                holiday_rate=data["holiday_rate"],
                vacation_rate=data["vacation_rate"],
            )
            self.security.audit("employee_edit", emp.code)
        except Exception as exc:
            self.banner.show(f"Update failed: {exc}", kind="error", auto_clear_ms=5000)
        self._refresh_list()

    def _open_capture(self, emp: Employee) -> None:
        dlg = FaceCaptureDialog(self, emp, self.engine, self.security)
        self.wait_window(dlg)
        if dlg.captured:
            label_map = {e.label_id: e.code for e in self.db.list_employees(include_inactive=True)}
            ok = self.engine.train_from_disk(label_map)
            if ok:
                self.banner.show(
                    f"Captured & trained {emp.full_name}.", kind="success", auto_clear_ms=4000
                )
                self.security.audit("face_train", f"{emp.code} retrained")
            else:
                self.banner.show("Saved samples but training failed.", kind="warning", auto_clear_ms=5000)

    def _toggle_active(self, emp: Employee) -> None:
        new_state = not bool(emp.active)
        self.db.set_employee_active(emp.code, new_state)
        self.security.audit("employee_toggle", f"{emp.code} active={new_state}")
        self._refresh_list()

    def _delete(self, emp: Employee) -> None:
        def _yes() -> None:
            self.db.delete_employee(emp.code)
            self.engine.delete_employee_samples(emp.code)
            label_map = {e.label_id: e.code for e in self.db.list_employees(include_inactive=True)}
            self.engine.train_from_disk(label_map)
            self.security.audit("employee_delete", emp.code)
            self._refresh_list()

        confirm(
            self,
            "Delete employee?",
            f"This will permanently delete {emp.full_name}, all face data, and time logs.",
            _yes,
        )

    def _retrain(self) -> None:
        label_map = {e.label_id: e.code for e in self.db.list_employees(include_inactive=True)}
        ok = self.engine.train_from_disk(label_map)
        if ok:
            self.banner.show("Face model retrained.", kind="success", auto_clear_ms=4000)
        else:
            self.banner.show("No samples on disk to train from.", kind="warning", auto_clear_ms=4000)


# ---------------------------------------------------------------------------
# Form dialog
# ---------------------------------------------------------------------------
class EmployeeFormDialog(ctk.CTkToplevel):
    def __init__(self, master, title: str, existing: Optional[Employee] = None) -> None:
        super().__init__(master)
        self.title(title)
        self.geometry("520x600")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()

        self.existing = existing
        self.result: Optional[Dict] = None

        ctk.CTkLabel(self, text=title, font=ctk.CTkFont(size=18, weight="bold")).pack(
            pady=(20, 6), padx=24, anchor="w"
        )

        self.entries: Dict[str, ctk.CTkEntry] = {}

        def add_field(key: str, label: str, default: str = "", show: Optional[str] = None) -> None:
            ctk.CTkLabel(self, text=label, anchor="w").pack(fill="x", padx=24, pady=(8, 0))
            entry = ctk.CTkEntry(self, height=36)
            entry.insert(0, default)
            if show:
                entry.configure(show=show)
            entry.pack(fill="x", padx=24, pady=(2, 0))
            self.entries[key] = entry

        add_field("code", "Employee Code  (unique, used as login id)", existing.code if existing else "")
        if existing:
            self.entries["code"].configure(state="disabled")

        add_field("full_name", "Full Name", existing.full_name if existing else "")
        add_field("manager_name", "Manager Name", existing.manager_name if existing else "")

        rates = ctk.CTkFrame(self, fg_color="transparent")
        rates.pack(fill="x", padx=24, pady=(12, 0))
        rates.grid_columnconfigure((0, 1), weight=1)

        def add_rate(parent, col: int, key: str, label: str, default: float) -> None:
            box = ctk.CTkFrame(parent, fg_color="transparent")
            box.grid(row=0, column=col, sticky="ew", padx=4)
            ctk.CTkLabel(box, text=label, anchor="w").pack(fill="x")
            e = ctk.CTkEntry(box, height=32)
            e.insert(0, f"{default:.2f}")
            e.pack(fill="x", pady=(2, 0))
            self.entries[key] = e

        add_rate(
            rates, 0, "hourly_rate", "Rate /Hr",
            existing.hourly_rate if existing else config.DEFAULT_HOURLY_RATE,
        )
        add_rate(
            rates, 1, "overtime_rate", "Overtime",
            existing.overtime_rate if existing else config.DEFAULT_OVERTIME_RATE,
        )

        rates2 = ctk.CTkFrame(self, fg_color="transparent")
        rates2.pack(fill="x", padx=24, pady=(8, 0))
        rates2.grid_columnconfigure((0, 1, 2), weight=1)
        add_rate(
            rates2, 0, "sick_rate", "Sick",
            existing.sick_rate if existing else config.DEFAULT_SICK_RATE,
        )
        add_rate(
            rates2, 1, "holiday_rate", "Holiday",
            existing.holiday_rate if existing else config.DEFAULT_HOLIDAY_RATE,
        )
        add_rate(
            rates2, 2, "vacation_rate", "Vacation",
            existing.vacation_rate if existing else config.DEFAULT_VACATION_RATE,
        )

        self.error_lbl = ctk.CTkLabel(self, text="", text_color="#d97757")
        self.error_lbl.pack(pady=(10, 0))

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.pack(side="bottom", pady=18)
        ctk.CTkButton(btns, text="Cancel", width=120, command=self.destroy).pack(side="left", padx=8)
        ctk.CTkButton(
            btns, text="Save", width=120,
            command=self._save, font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(side="left", padx=8)

    def _save(self) -> None:
        try:
            code = self.entries["code"].get().strip()
            full_name = self.entries["full_name"].get().strip()
            manager_name = self.entries["manager_name"].get().strip()
            if not code or not full_name:
                raise ValueError("Code and full name are required.")
            data = {
                "code": code,
                "full_name": full_name,
                "manager_name": manager_name,
            }
            for key in ("hourly_rate", "overtime_rate", "sick_rate", "holiday_rate", "vacation_rate"):
                data[key] = float(self.entries[key].get().strip())
            self.result = data
            self.destroy()
        except Exception as exc:
            self.error_lbl.configure(text=f"Invalid input: {exc}")


# ---------------------------------------------------------------------------
# Capture dialog
# ---------------------------------------------------------------------------
class FaceCaptureDialog(ctk.CTkToplevel):
    def __init__(self, master, employee: Employee, engine: FaceEngine, security: SecurityManager) -> None:
        super().__init__(master)
        self.title(f"Capture face - {employee.full_name}")
        self.geometry("740x640")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()

        self.employee = employee
        self.engine = engine
        self.security = security
        self.captured = 0
        self.target = config.FACE_SAMPLES_COUNT
        self._photo: Optional[ImageTk.PhotoImage] = None
        self._after_id: Optional[str] = None
        self._auto_capture = True
        self._last_capture_ts = 0.0
        self._running = False

        self.camera = CameraStream(index=0)
        self._build_ui()
        self._start()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        ctk.CTkLabel(
            self,
            text=f"Capturing face samples for {self.employee.full_name}",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).pack(pady=(16, 4))
        ctk.CTkLabel(
            self,
            text=(
                "Look straight at the camera. Slowly turn your head a little - "
                "left, right, up, down - while samples are captured.\n"
                "All samples are encrypted with your admin key before being saved."
            ),
            font=ctk.CTkFont(size=12),
            text_color=("#444", "#aaa"),
            justify="center",
        ).pack(pady=(0, 8))

        self.canvas = ctk.CTkLabel(
            self,
            text="Starting camera...",
            width=CANVAS_W,
            height=CANVAS_H,
            fg_color=("#e6e7ea", "#101317"),
            corner_radius=10,
        )
        self.canvas.pack(padx=24, pady=8)

        self.progress = ctk.CTkProgressBar(self, width=520, height=14)
        self.progress.pack(pady=(8, 4))
        self.progress.set(0)

        self.counter_lbl = ctk.CTkLabel(self, text=f"0 / {self.target}")
        self.counter_lbl.pack()

        self.banner = StatusBanner(self)
        self.banner.pack(fill="x", padx=24, pady=8)

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.pack(side="bottom", pady=16)
        self.toggle_auto_btn = ctk.CTkButton(
            btns, text="Auto-capture: ON", width=160, command=self._toggle_auto,
            fg_color="#0B6623", hover_color="#0a5520",
        )
        self.toggle_auto_btn.pack(side="left", padx=8)
        self.manual_btn = ctk.CTkButton(
            btns, text="Capture Manually", width=160, command=self._capture_one,
        )
        self.manual_btn.pack(side="left", padx=8)
        ctk.CTkButton(
            btns, text="Done", width=120, command=self._on_close,
            font=ctk.CTkFont(weight="bold"),
        ).pack(side="left", padx=8)

    def _toggle_auto(self) -> None:
        self._auto_capture = not self._auto_capture
        if self._auto_capture:
            self.toggle_auto_btn.configure(
                text="Auto-capture: ON", fg_color="#0B6623", hover_color="#0a5520"
            )
        else:
            self.toggle_auto_btn.configure(
                text="Auto-capture: OFF", fg_color="#444", hover_color="#333"
            )

    def _start(self) -> None:
        if not self.camera.start():
            self.banner.show(self.camera.error or "Camera unavailable.", kind="error")
            return
        self._running = True
        self._tick()

    def _tick(self) -> None:
        if not self._running:
            return
        frame = self.camera.read()
        if frame is None:
            self._after_id = self.after(50, self._tick)
            return
        boxes = self.engine.detect_faces(frame)
        for (x, y, w, h) in boxes:
            cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 200, 0), 2)

        # Auto-capture: largest face every ~0.4s when we've finished < target samples.
        if (
            self._auto_capture
            and boxes
            and self.captured < self.target
            and (time.time() - self._last_capture_ts) > 0.4
        ):
            self._capture_from_frame(frame, boxes)

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        img = Image.fromarray(rgb).resize((CANVAS_W, CANVAS_H))
        self._photo = ImageTk.PhotoImage(img)
        self.canvas.configure(image=self._photo, text="")
        self._after_id = self.after(33, self._tick)

    def _capture_one(self) -> None:
        frame = self.camera.read()
        if frame is None:
            return
        boxes = self.engine.detect_faces(frame)
        if not boxes:
            self.banner.show("No face detected - try again.", kind="warning", auto_clear_ms=2000)
            return
        self._capture_from_frame(frame, boxes)

    def _capture_from_frame(self, frame, boxes: List) -> None:
        if self.captured >= self.target:
            return
        # Pick the largest face box.
        biggest = max(boxes, key=lambda b: b[2] * b[3])
        face = self.engine.crop_face(frame, biggest)
        try:
            self.engine.save_sample(self.employee.code, self.captured + 1, face)
        except Exception as exc:
            self.banner.show(f"Save failed: {exc}", kind="error", auto_clear_ms=4000)
            return
        self.captured += 1
        self._last_capture_ts = time.time()
        self.progress.set(self.captured / self.target)
        self.counter_lbl.configure(text=f"{self.captured} / {self.target}")
        if self.captured == self.target:
            self.banner.show("All samples captured. Click 'Done' to finish.", kind="success")

    def _on_close(self) -> None:
        self._running = False
        if self._after_id:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
        self.camera.stop()
        self.destroy()
