"""Settings view: change admin password, retrain model, open data folder."""
from __future__ import annotations

import os
import subprocess
from typing import Optional

import customtkinter as ctk

import config
from app.database import LocalDB
from app.face_engine import FaceEngine
from app.security import SecurityManager
from app.ui.components import StatusBanner


class SettingsView(ctk.CTkFrame):
    def __init__(
        self,
        master,
        db: LocalDB,
        security: SecurityManager,
        engine: FaceEngine,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self.db = db
        self.security = security
        self.engine = engine
        self._build_ui()

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            self,
            text="Settings",
            font=ctk.CTkFont(size=22, weight="bold"),
        ).grid(row=0, column=0, sticky="w", padx=24, pady=(20, 6))

        scroll = ctk.CTkScrollableFrame(self, corner_radius=12)
        scroll.grid(row=1, column=0, sticky="nsew", padx=24, pady=(8, 24))
        scroll.grid_columnconfigure(0, weight=1)

        # ---- change password ----
        pw_card = ctk.CTkFrame(scroll, corner_radius=10)
        pw_card.grid(row=0, column=0, sticky="ew", padx=4, pady=8)
        pw_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            pw_card, text="Change Admin Password",
            font=ctk.CTkFont(size=15, weight="bold"),
        ).grid(row=0, column=0, padx=18, pady=(16, 4), sticky="w")
        ctk.CTkLabel(
            pw_card,
            text="Choose a strong password. Without it, the encrypted face data cannot be decrypted.",
            text_color=("#444", "#aaa"),
        ).grid(row=1, column=0, padx=18, pady=(0, 8), sticky="w")

        self.pw_old = ctk.CTkEntry(pw_card, placeholder_text="Current password", show="•", height=34)
        self.pw_old.grid(row=2, column=0, padx=18, pady=4, sticky="ew")
        self.pw_new = ctk.CTkEntry(pw_card, placeholder_text="New password", show="•", height=34)
        self.pw_new.grid(row=3, column=0, padx=18, pady=4, sticky="ew")
        self.pw_new2 = ctk.CTkEntry(pw_card, placeholder_text="Confirm new password", show="•", height=34)
        self.pw_new2.grid(row=4, column=0, padx=18, pady=4, sticky="ew")

        self.pw_msg = ctk.CTkLabel(pw_card, text="", text_color="#d97757")
        self.pw_msg.grid(row=5, column=0, padx=18, pady=(4, 0), sticky="w")

        ctk.CTkButton(
            pw_card, text="Update Password", width=200, height=38,
            command=self._change_password,
            font=ctk.CTkFont(weight="bold"),
        ).grid(row=6, column=0, padx=18, pady=14, sticky="w")

        # ---- model ops ----
        model_card = ctk.CTkFrame(scroll, corner_radius=10)
        model_card.grid(row=1, column=0, sticky="ew", padx=4, pady=8)

        ctk.CTkLabel(
            model_card, text="Face Recognition Model",
            font=ctk.CTkFont(size=15, weight="bold"),
        ).grid(row=0, column=0, padx=18, pady=(16, 4), sticky="w")
        self.model_status = ctk.CTkLabel(model_card, text="", text_color=("#444", "#aaa"))
        self.model_status.grid(row=1, column=0, padx=18, pady=(0, 8), sticky="w")

        ctk.CTkButton(
            model_card, text="Retrain from samples", width=200, height=36,
            command=self._retrain,
        ).grid(row=2, column=0, padx=18, pady=(0, 16), sticky="w")

        # ---- folders ----
        files_card = ctk.CTkFrame(scroll, corner_radius=10)
        files_card.grid(row=2, column=0, sticky="ew", padx=4, pady=8)
        ctk.CTkLabel(
            files_card, text="Files & Folders",
            font=ctk.CTkFont(size=15, weight="bold"),
        ).grid(row=0, column=0, padx=18, pady=(16, 4), sticky="w")

        for idx, (label, path) in enumerate([
            ("Open data folder", config.DATA_DIR),
            ("Open exports folder", config.EXPORTS_DIR),
            ("Open audit log folder", config.LOGS_DIR),
        ]):
            ctk.CTkButton(
                files_card, text=label, width=200, height=34,
                command=lambda p=path: self._open_folder(p),
                fg_color="#444", hover_color="#333",
            ).grid(row=1 + idx, column=0, padx=18, pady=4, sticky="w")
        ctk.CTkLabel(files_card, text="").grid(row=10, column=0, pady=(0, 8))

        # ---- about ----
        about = ctk.CTkFrame(scroll, corner_radius=10)
        about.grid(row=3, column=0, sticky="ew", padx=4, pady=8)
        ctk.CTkLabel(
            about, text="About", font=ctk.CTkFont(size=15, weight="bold"),
        ).grid(row=0, column=0, padx=18, pady=(16, 4), sticky="w")
        ctk.CTkLabel(
            about,
            text=(
                f"{config.APP_NAME}  v{config.APP_VERSION}\n"
                "Local-first attendance with face recognition. All face data is "
                "encrypted at rest with AES-128 + HMAC.\n"
                f"Session timeout: {config.SESSION_TIMEOUT_MINUTES} minutes.\n"
                f"Confidence threshold: {config.FACE_CONFIDENCE_THRESHOLD:.0f}  "
                f"(lower = stricter)."
            ),
            justify="left",
            text_color=("#444", "#aaa"),
        ).grid(row=1, column=0, padx=18, pady=(0, 14), sticky="w")

        # ---- banner ----
        self.banner = StatusBanner(scroll)
        self.banner.grid(row=99, column=0, sticky="ew", padx=4, pady=8)

    # ---------------------------------------------------------- handlers
    def on_show(self) -> None:
        if self.engine.is_trained:
            self.model_status.configure(
                text=f"Model trained for {len(self.engine.known_codes)} employees."
            )
        else:
            self.model_status.configure(
                text="Model is not trained. Add an employee to train."
            )

    def on_hide(self) -> None:
        pass

    def _change_password(self) -> None:
        old = self.pw_old.get()
        new = self.pw_new.get()
        new2 = self.pw_new2.get()
        self.pw_msg.configure(text="")
        if not old or not new:
            self.pw_msg.configure(text="Fill in all fields.")
            return
        if new != new2:
            self.pw_msg.configure(text="New passwords do not match.")
            return
        if len(new) < config.MIN_ADMIN_PASSWORD_LEN:
            self.pw_msg.configure(
                text=f"New password must be at least {config.MIN_ADMIN_PASSWORD_LEN} characters."
            )
            return
        try:
            ok = self.security.change_password(old, new)
        except Exception as exc:
            self.pw_msg.configure(text=str(exc))
            return
        if not ok:
            self.pw_msg.configure(text="Current password is incorrect.")
            return
        self.security.audit("password_change", "admin password changed")
        self.pw_old.delete(0, "end")
        self.pw_new.delete(0, "end")
        self.pw_new2.delete(0, "end")
        self.banner.show("Password updated.", kind="success", auto_clear_ms=4000)

    def _retrain(self) -> None:
        label_map = {e.label_id: e.code for e in self.db.list_employees(include_inactive=True)}
        ok = self.engine.train_from_disk(label_map)
        if ok:
            self.banner.show("Face model retrained.", kind="success", auto_clear_ms=4000)
            self.model_status.configure(
                text=f"Model trained for {len(self.engine.known_codes)} employees."
            )
        else:
            self.banner.show(
                "No samples on disk - capture faces first.",
                kind="warning", auto_clear_ms=4000,
            )

    @staticmethod
    def _open_folder(path) -> None:
        try:
            os.startfile(str(path))  # type: ignore[attr-defined]
        except AttributeError:  # pragma: no cover - non-Windows
            subprocess.Popen(["xdg-open", str(path)])
