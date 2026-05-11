"""Face Scanner Time Tracker - desktop application entry point.

Run with:  python main.py
"""
from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path


def _ensure_tcl_paths() -> None:
    """Auto-fix the Python 3.13 Windows install layout where ``init.tcl``
    lives under ``<python>/tcl/tcl8.6`` instead of ``<python>/lib/tcl8.6``.

    Without this the Tk runtime fails with::

        TclError: Can't find a usable init.tcl in the following directories...

    Setting ``TCL_LIBRARY`` / ``TK_LIBRARY`` *before* tkinter is imported is
    the canonical workaround.
    """
    if os.environ.get("TCL_LIBRARY") and os.environ.get("TK_LIBRARY"):
        return
    base = Path(sys.base_prefix)
    candidates = [
        (base / "tcl" / "tcl8.6", base / "tcl" / "tk8.6"),
        (base / "lib" / "tcl8.6", base / "lib" / "tk8.6"),
        (base / "Library" / "lib" / "tcl8.6", base / "Library" / "lib" / "tk8.6"),
    ]
    for tcl_dir, tk_dir in candidates:
        if (tcl_dir / "init.tcl").exists():
            os.environ["TCL_LIBRARY"] = str(tcl_dir)
            os.environ["TK_LIBRARY"] = str(tk_dir)
            return


_ensure_tcl_paths()

import customtkinter as ctk  # noqa: E402  (must come after _ensure_tcl_paths)

import config  # noqa: E402
from app.security import SecurityManager  # noqa: E402
from app.ui.login_window import LoginWindow  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402


def main() -> int:
    ctk.set_appearance_mode(config.APP_APPEARANCE)
    ctk.set_default_color_theme(config.APP_THEME)

    security = SecurityManager()

    while True:
        login_state = {"ok": False}

        def _on_login_success() -> None:
            login_state["ok"] = True

        login = LoginWindow(security, on_success=_on_login_success)
        login.mainloop()

        if not login_state["ok"] or not security.authenticated:
            return 0  # user closed the login window without authenticating

        relogin = {"again": False}

        def _on_logout() -> None:
            relogin["again"] = True

        main_win = MainWindow(security, on_logout=_on_logout)
        main_win.mainloop()

        if not relogin["again"]:
            return 0  # window closed normally
        # otherwise loop back to the login screen


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        try:
            from tkinter import messagebox
            messagebox.showerror(
                "Fatal error",
                "An unexpected error occurred.  See console / audit log for details.",
            )
        except Exception:
            pass
        sys.exit(1)
