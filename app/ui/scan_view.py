"""Live scan view: camera feed -> auto clock-in / clock-out."""
from __future__ import annotations

import time
from datetime import datetime
from typing import Dict, List, Optional

import customtkinter as ctk
import cv2
from PIL import Image, ImageTk

import config
from app.database import LocalDB
from app.face_engine import DetectedFace, FaceEngine
from app.security import SecurityManager
from app.ui.components import CameraStream, StatusBanner


CANVAS_W = 640
CANVAS_H = 480


class ScanView(ctk.CTkFrame):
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

        self.camera = CameraStream(index=0)
        self._after_id: Optional[str] = None
        self._cooldowns: Dict[str, float] = {}  # employee_code -> next_allowed_ts
        self._activity: List[str] = []
        self._photo: Optional[ImageTk.PhotoImage] = None
        self._is_active = False

        self._build_ui()

    # ---------------------------------------------------------- UI
    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=2)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            self,
            text="Clock In / Out",
            font=ctk.CTkFont(size=22, weight="bold"),
        ).grid(row=0, column=0, sticky="w", padx=24, pady=(20, 6))
        ctk.CTkLabel(
            self,
            text="Look at the camera. The system will automatically clock you in or out.",
            font=ctk.CTkFont(size=13),
            text_color=("#444", "#aaa"),
        ).grid(row=0, column=1, sticky="w", padx=8, pady=(20, 6))

        # ---- camera card
        cam_card = ctk.CTkFrame(self, corner_radius=14)
        cam_card.grid(row=1, column=0, padx=(24, 12), pady=(8, 24), sticky="nsew")
        cam_card.grid_rowconfigure(0, weight=1)
        cam_card.grid_columnconfigure(0, weight=1)

        self.canvas = ctk.CTkLabel(
            cam_card,
            text="Camera is off",
            width=CANVAS_W,
            height=CANVAS_H,
            fg_color=("#e6e7ea", "#101317"),
            corner_radius=10,
        )
        self.canvas.grid(row=0, column=0, padx=14, pady=14)

        controls = ctk.CTkFrame(cam_card, fg_color="transparent")
        controls.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 14))
        controls.grid_columnconfigure(0, weight=1)

        self.toggle_btn = ctk.CTkButton(
            controls,
            text="Start Scanning",
            command=self._toggle,
            height=44,
            font=ctk.CTkFont(size=14, weight="bold"),
        )
        self.toggle_btn.grid(row=0, column=0, sticky="ew")

        # ---- side panel
        side = ctk.CTkFrame(self, corner_radius=14)
        side.grid(row=1, column=1, padx=(12, 24), pady=(8, 24), sticky="nsew")
        side.grid_columnconfigure(0, weight=1)
        side.grid_rowconfigure(3, weight=1)

        self.banner = StatusBanner(side)
        self.banner.grid(row=0, column=0, padx=14, pady=(14, 8), sticky="ew")
        self.banner.show("Idle. Click 'Start Scanning' to begin.", kind="muted")

        ctk.CTkLabel(
            side,
            text="Recognition Status",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).grid(row=1, column=0, padx=18, pady=(8, 0), sticky="w")
        self.status_lbl = ctk.CTkLabel(
            side,
            text="No face in view.",
            font=ctk.CTkFont(size=12),
            text_color=("#444", "#aaa"),
        )
        self.status_lbl.grid(row=2, column=0, padx=18, pady=(0, 12), sticky="w")

        ctk.CTkLabel(
            side,
            text="Today's Activity",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).grid(row=3, column=0, padx=18, pady=(8, 4), sticky="nw")
        self.activity_box = ctk.CTkTextbox(
            side, font=ctk.CTkFont(family="Consolas", size=12), wrap="none"
        )
        self.activity_box.grid(row=4, column=0, padx=14, pady=(0, 14), sticky="nsew")
        side.grid_rowconfigure(4, weight=1)
        self.activity_box.configure(state="disabled")

    # ------------------------------------------------------ lifecycle hooks
    def on_show(self) -> None:
        if not self.engine.is_trained:
            self.banner.show(
                "No employees enrolled yet. Go to 'Employees' to add one.",
                kind="warning",
            )

    def on_hide(self) -> None:
        if self._is_active:
            self._stop()

    # -------------------------------------------------------- toggle
    def _toggle(self) -> None:
        if self._is_active:
            self._stop()
        else:
            self._start()

    def _start(self) -> None:
        if not self.engine.is_trained:
            self.banner.show(
                "Cannot start - no employees enrolled. Add one in 'Employees'.",
                kind="error",
            )
            return
        if not self.camera.start():
            self.banner.show(self.camera.error or "Camera unavailable.", kind="error")
            return
        self._is_active = True
        self.toggle_btn.configure(text="Stop Scanning", fg_color="#a02020", hover_color="#7a1818")
        self.banner.show("Scanning live camera...", kind="info")
        self._tick()

    def _stop(self) -> None:
        self._is_active = False
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        self.camera.stop()
        self.canvas.configure(image="", text="Camera is off")
        self._photo = None
        self.toggle_btn.configure(text="Start Scanning", fg_color=("#1f6feb", "#1f6feb"),
                                   hover_color=("#1857c4", "#1857c4"))
        self.banner.show("Stopped.", kind="muted")
        self.status_lbl.configure(text="No face in view.")

    # --------------------------------------------------------- main loop
    def _tick(self) -> None:
        if not self._is_active:
            return
        frame = self.camera.read()
        if frame is None:
            self._after_id = self.after(50, self._tick)
            return

        detections = self.engine.recognize(frame)
        self._draw_overlays(frame, detections)
        self._update_status(detections)
        self._handle_clock_actions(detections)

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        img = Image.fromarray(rgb).resize((CANVAS_W, CANVAS_H))
        self._photo = ImageTk.PhotoImage(img)
        self.canvas.configure(image=self._photo, text="")
        self._after_id = self.after(33, self._tick)

    @staticmethod
    def _draw_overlays(frame, detections: List[DetectedFace]) -> None:
        for face in detections:
            color = (0, 200, 0) if face.is_match else (0, 100, 240)
            cv2.rectangle(frame, (face.x, face.y), (face.x + face.w, face.y + face.h), color, 2)
            label = "Unknown"
            if face.is_match and face.employee_code is not None:
                label = f"{face.employee_code}  conf={face.confidence:.0f}"
            cv2.putText(
                frame,
                label,
                (face.x, max(0, face.y - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                color,
                2,
                cv2.LINE_AA,
            )

    def _update_status(self, detections: List[DetectedFace]) -> None:
        if not detections:
            self.status_lbl.configure(text="No face in view.")
            return
        match = next((d for d in detections if d.is_match and d.employee_code), None)
        if match is None:
            unknown = detections[0]
            conf = unknown.confidence
            text = "Unknown face detected."
            if conf is not None:
                text += f"  (confidence {conf:.0f}, must be < {config.FACE_CONFIDENCE_THRESHOLD:.0f})"
            self.status_lbl.configure(text=text)
            return
        emp = self.db.get_employee_by_code(match.employee_code)
        if emp is None:
            self.status_lbl.configure(text="Recognized but employee record missing.")
            return
        self.status_lbl.configure(
            text=f"Recognized: {emp.full_name}  (conf {match.confidence:.0f})"
        )

    # --------------------------------------------------- clock actions
    def _handle_clock_actions(self, detections: List[DetectedFace]) -> None:
        now = time.time()
        for face in detections:
            if not face.is_match or not face.employee_code:
                continue
            code = face.employee_code
            if self._cooldowns.get(code, 0) > now:
                continue
            emp = self.db.get_employee_by_code(code)
            if emp is None or not emp.active:
                continue

            action, log = self.db.clock(code, datetime.now())
            self._cooldowns[code] = now + config.SCAN_COOLDOWN_SECONDS
            self.security.audit(
                "clock",
                f"{code} {action} at {log.clock_in if action == 'IN' else log.clock_out}",
            )
            ts = datetime.now().strftime("%H:%M:%S")
            line = f"[{ts}] {emp.full_name}  -  CLOCK {action}"
            self._activity.insert(0, line)
            self._activity = self._activity[:50]
            self._refresh_activity()

            kind = "success" if action == "IN" else "info"
            self.banner.show(
                f"{emp.full_name} clocked {action} at {ts}", kind=kind, auto_clear_ms=4000
            )
            # Only one clock-action per tick, so different people don't collide.
            break

    def _refresh_activity(self) -> None:
        self.activity_box.configure(state="normal")
        self.activity_box.delete("1.0", "end")
        self.activity_box.insert("1.0", "\n".join(self._activity))
        self.activity_box.configure(state="disabled")
