"""Sync view: push local records to MySQL."""
from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path
from tkinter import filedialog
from typing import Optional

import customtkinter as ctk

import config
from app.database import LocalDB
from app.security import SecurityManager
from app.sync import SyncManager
from app.ui.components import StatusBanner


class SyncView(ctk.CTkFrame):
    def __init__(
        self,
        master,
        db: LocalDB,
        sync_manager: SyncManager,
        security: SecurityManager,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self.db = db
        self.sync_manager = sync_manager
        self.security = security
        self._build_ui()

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(
            self,
            text="Online Sync (MySQL)",
            font=ctk.CTkFont(size=22, weight="bold"),
        ).grid(row=0, column=0, sticky="w", padx=24, pady=(20, 6))
        ctk.CTkLabel(
            self,
            text="Push employees, time logs and overrides to a MySQL database for "
                 "centralized reporting. Face data is never sent.",
            text_color=("#444", "#aaa"),
        ).grid(row=1, column=0, sticky="w", padx=24, pady=(0, 8))

        body = ctk.CTkFrame(self, corner_radius=12)
        body.grid(row=2, column=0, sticky="nsew", padx=24, pady=(8, 24))
        body.grid_columnconfigure(0, weight=1)

        # ---- status card
        status_box = ctk.CTkFrame(body, corner_radius=10)
        status_box.grid(row=0, column=0, sticky="ew", padx=20, pady=20)
        status_box.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            status_box,
            text="Configuration",
            font=ctk.CTkFont(size=15, weight="bold"),
        ).grid(row=0, column=0, columnspan=2, padx=18, pady=(14, 8), sticky="w")

        self.cfg_status = ctk.CTkLabel(
            status_box, text="Checking...", font=ctk.CTkFont(size=12)
        )
        self.cfg_status.grid(row=1, column=0, columnspan=2, padx=18, pady=(0, 6), sticky="w")

        ctk.CTkLabel(
            status_box,
            text=f"Edit  .env  in:  {config.ENV_PATH}",
            font=ctk.CTkFont(size=11),
            text_color=("#666", "#888"),
        ).grid(row=2, column=0, columnspan=2, padx=18, pady=(0, 14), sticky="w")

        ctk.CTkButton(
            status_box, text="Open .env folder", width=160,
            fg_color="#444", hover_color="#333",
            command=self._open_env_folder,
        ).grid(row=3, column=0, padx=18, pady=(0, 14), sticky="w")
        ctk.CTkButton(
            status_box, text="Test Connection", width=160, command=self._test_connection,
        ).grid(row=3, column=1, padx=18, pady=(0, 14), sticky="w")

        # ---- sync card
        sync_box = ctk.CTkFrame(body, corner_radius=10)
        sync_box.grid(row=1, column=0, sticky="ew", padx=20, pady=(0, 20))
        sync_box.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            sync_box, text="Push to MySQL", font=ctk.CTkFont(size=15, weight="bold"),
        ).grid(row=0, column=0, padx=18, pady=(14, 4), sticky="w")

        self.last_sync_lbl = ctk.CTkLabel(
            sync_box,
            text="Last sync: never",
            font=ctk.CTkFont(size=12),
            text_color=("#444", "#aaa"),
        )
        self.last_sync_lbl.grid(row=1, column=0, padx=18, pady=(0, 4), sticky="w")
        self.queue_lbl = ctk.CTkLabel(sync_box, text="", text_color=("#444", "#aaa"))
        self.queue_lbl.grid(row=2, column=0, padx=18, pady=(0, 14), sticky="w")

        self.sync_btn = ctk.CTkButton(
            sync_box, text="Sync Now", width=200, height=42,
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self._sync_now,
        )
        self.sync_btn.grid(row=3, column=0, padx=18, pady=(0, 14), sticky="w")

        # ---- result banner
        self.banner = StatusBanner(body)
        self.banner.grid(row=2, column=0, sticky="ew", padx=20, pady=(0, 20))

    # ----------------------------------------------------- show / hide
    def on_show(self) -> None:
        self._refresh_status()

    def on_hide(self) -> None:
        pass

    # ---------------------------------------------------------- helpers
    def _refresh_status(self) -> None:
        if self.sync_manager.is_configured():
            self.cfg_status.configure(
                text="MySQL configuration found in .env  (host, user, database set)",
                text_color="#0B6623",
            )
        else:
            self.cfg_status.configure(
                text="No MySQL configuration. Copy .env.example to .env and fill it in.",
                text_color="#a06800",
            )

        last = self.db.get_setting("last_sync_at")
        self.last_sync_lbl.configure(
            text=f"Last sync: {last if last else 'never'}"
        )

        unsynced_logs = len(self.db.unsynced_logs())
        unsynced_ov = len(self.db.unsynced_overrides())
        self.queue_lbl.configure(
            text=f"Pending changes: {unsynced_logs} time logs, {unsynced_ov} overrides"
        )

    def _open_env_folder(self) -> None:
        # Open the project root (where .env lives) using the OS default handler.
        import os
        try:
            os.startfile(str(config.BASE_DIR))  # type: ignore[attr-defined]
        except AttributeError:  # pragma: no cover - non-Windows fallback
            import subprocess
            subprocess.Popen(["xdg-open", str(config.BASE_DIR)])

    def _test_connection(self) -> None:
        self.banner.show("Testing connection...", kind="info")
        ok, msg = self.sync_manager.test_connection()
        if ok:
            self.banner.show("MySQL connection OK.", kind="success", auto_clear_ms=4000)
        else:
            self.banner.show(f"Connection failed: {msg}", kind="error", auto_clear_ms=8000)

    def _sync_now(self) -> None:
        self.sync_btn.configure(state="disabled", text="Syncing...")
        self.banner.show("Pushing to MySQL...", kind="info")

        def worker() -> None:
            result = self.sync_manager.push()
            self.after(0, lambda: self._on_sync_done(result))

        threading.Thread(target=worker, daemon=True).start()

    def _on_sync_done(self, result) -> None:
        self.sync_btn.configure(state="normal", text="Sync Now")
        if result.ok:
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.db.set_setting("last_sync_at", now_str)
            self.security.audit("sync_push", result.summary())
            self.banner.show(result.summary(), kind="success", auto_clear_ms=8000)
        else:
            self.banner.show(result.summary(), kind="error", auto_clear_ms=10000)
        self._refresh_status()
