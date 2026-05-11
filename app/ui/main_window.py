"""Main application window: sidebar nav + swappable content panel."""
from __future__ import annotations

import time
from typing import Callable, Dict, Optional

import customtkinter as ctk

import config
from app.database import LocalDB
from app.face_engine import FaceEngine
from app.security import SecurityManager
from app.sync import SyncManager
from app.ui.employees_view import EmployeesView
from app.ui.scan_view import ScanView
from app.ui.settings_view import SettingsView
from app.ui.sync_view import SyncView
from app.ui.timesheet_view import TimesheetView


NAV_ITEMS = [
    ("scan", "  Clock In / Out", "Live face scan and clock in/out"),
    ("employees", "  Employees", "Register and manage employees"),
    ("timesheet", "  Time Sheet", "View and export biweekly timesheets"),
    ("sync", "  Sync", "Push records to MySQL"),
    ("settings", "  Settings", "Admin password and preferences"),
]


class MainWindow(ctk.CTk):
    def __init__(
        self,
        security: SecurityManager,
        on_logout: Callable[[], None],
    ) -> None:
        super().__init__()
        self.security = security
        self.on_logout = on_logout
        self.db = LocalDB()
        self.engine = FaceEngine(security)
        self.sync_manager = SyncManager(self.db)

        self.title(config.APP_NAME)
        w, h = 1180, 760
        self.geometry(f"{w}x{h}")
        self.minsize(*config.APP_WINDOW_MIN)

        self._views: Dict[str, ctk.CTkFrame] = {}
        self._active_view: Optional[str] = None
        self._nav_buttons: Dict[str, ctk.CTkButton] = {}

        self._build_layout()
        self.show_view("scan")

        # Idle session timeout watcher
        self.bind_all("<Button-1>", self._touch_session, add="+")
        self.bind_all("<Key>", self._touch_session, add="+")
        self.after(30_000, self._check_session)

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # --------------------------------------------------------------- layout
    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # ---- Sidebar
        self.sidebar = ctk.CTkFrame(self, width=232, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsw")
        self.sidebar.grid_propagate(False)
        self.sidebar.grid_rowconfigure(99, weight=1)

        ctk.CTkLabel(
            self.sidebar,
            text="Face Scanner",
            font=ctk.CTkFont(size=20, weight="bold"),
        ).grid(row=0, column=0, padx=20, pady=(24, 2), sticky="w")
        ctk.CTkLabel(
            self.sidebar,
            text="Time Sheet Tracker",
            font=ctk.CTkFont(size=12),
            text_color=("#555", "#888"),
        ).grid(row=1, column=0, padx=20, pady=(0, 18), sticky="w")

        for idx, (key, label, _tip) in enumerate(NAV_ITEMS, start=2):
            btn = ctk.CTkButton(
                self.sidebar,
                text=label,
                anchor="w",
                fg_color="transparent",
                text_color=("#222", "#ddd"),
                hover_color=("#dcdcdc", "#2a2d2e"),
                font=ctk.CTkFont(size=14),
                height=42,
                corner_radius=8,
                command=lambda k=key: self.show_view(k),
            )
            btn.grid(row=idx, column=0, padx=12, pady=2, sticky="ew")
            self._nav_buttons[key] = btn

        ctk.CTkLabel(
            self.sidebar,
            text=f"Session: admin",
            font=ctk.CTkFont(size=11),
            text_color=("#555", "#888"),
        ).grid(row=98, column=0, padx=20, pady=(0, 4), sticky="w")

        ctk.CTkButton(
            self.sidebar,
            text="Lock & Sign Out",
            fg_color="#a02020",
            hover_color="#7a1818",
            command=self._handle_logout,
            height=36,
        ).grid(row=100, column=0, padx=18, pady=18, sticky="ew")

        # ---- Content
        self.content = ctk.CTkFrame(self, corner_radius=0, fg_color=("#f5f6f8", "#1d1f23"))
        self.content.grid(row=0, column=1, sticky="nsew")
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(0, weight=1)

        # Lazy-instantiate views, but hold refs so they keep state.
        self._views["scan"] = ScanView(self.content, self.db, self.engine, self.security)
        self._views["employees"] = EmployeesView(
            self.content, self.db, self.engine, self.security
        )
        self._views["timesheet"] = TimesheetView(self.content, self.db, self.security)
        self._views["sync"] = SyncView(self.content, self.db, self.sync_manager, self.security)
        self._views["settings"] = SettingsView(self.content, self.db, self.security, self.engine)

        for v in self._views.values():
            v.grid(row=0, column=0, sticky="nsew")

    # --------------------------------------------------------- navigation
    def show_view(self, key: str) -> None:
        view = self._views.get(key)
        if view is None:
            return
        if self._active_view and self._active_view in self._views:
            prev = self._views[self._active_view]
            if hasattr(prev, "on_hide"):
                prev.on_hide()
        view.tkraise()
        if hasattr(view, "on_show"):
            view.on_show()
        self._active_view = key
        self._highlight_nav(key)

    def _highlight_nav(self, key: str) -> None:
        for k, btn in self._nav_buttons.items():
            if k == key:
                btn.configure(fg_color=("#1f6feb", "#1f6feb"), text_color="#FFFFFF")
            else:
                btn.configure(fg_color="transparent", text_color=("#222", "#ddd"))

    # ------------------------------------------------------- session ops
    def _touch_session(self, _event=None) -> None:
        self.security.touch()

    def _check_session(self) -> None:
        if not self.security.authenticated:
            self._handle_logout(forced=True)
            return
        self.after(30_000, self._check_session)

    def _handle_logout(self, forced: bool = False) -> None:
        for v in self._views.values():
            if hasattr(v, "on_hide"):
                v.on_hide()
        self.security.audit("logout", "session ended" + (" (timeout)" if forced else ""))
        self.security.logout()
        self.destroy()
        self.on_logout()

    def _on_close(self) -> None:
        for v in self._views.values():
            if hasattr(v, "on_hide"):
                v.on_hide()
        self.security.audit("exit", "application closed")
        self.security.logout()
        self.destroy()
