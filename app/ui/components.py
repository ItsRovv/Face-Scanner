"""Shared UI helpers: camera stream, simple toast/status banner, styled cards."""
from __future__ import annotations

import threading
import time
from typing import Callable, Optional

import cv2
import customtkinter as ctk
import numpy as np


class CameraStream:
    """Background camera reader that always serves the freshest frame.

    Using a daemon thread keeps the UI responsive even if the underlying
    ``VideoCapture`` is slow to initialize on Windows DirectShow.
    """

    def __init__(self, index: int = 0) -> None:
        self.index = index
        self._cap: Optional[cv2.VideoCapture] = None
        self._lock = threading.Lock()
        self._frame: Optional[np.ndarray] = None
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self.error: Optional[str] = None

    def start(self) -> bool:
        if self._running:
            return True
        # CAP_DSHOW avoids the long initial delay on most Windows webcams.
        self._cap = cv2.VideoCapture(self.index, cv2.CAP_DSHOW)
        if not self._cap.isOpened():
            self._cap.release()
            self._cap = cv2.VideoCapture(self.index)
        if not self._cap.isOpened():
            self.error = "Could not open camera. Check that a webcam is connected and not in use."
            self._cap = None
            return False
        self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return True

    def _loop(self) -> None:
        assert self._cap is not None
        while self._running:
            ok, frame = self._cap.read()
            if not ok:
                time.sleep(0.05)
                continue
            with self._lock:
                self._frame = frame
            time.sleep(0.01)

    def read(self) -> Optional[np.ndarray]:
        with self._lock:
            return None if self._frame is None else self._frame.copy()

    def stop(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
        if self._cap is not None:
            self._cap.release()
            self._cap = None
        self._frame = None


class StatusBanner(ctk.CTkFrame):
    """Inline status line that flashes a message in green / red / blue."""

    PALETTE = {
        "info": ("#1f6feb", "#FFFFFF"),
        "success": ("#0B6623", "#FFFFFF"),
        "warning": ("#a06800", "#FFFFFF"),
        "error": ("#a02020", "#FFFFFF"),
        "muted": ("#3a3a3a", "#dddddd"),
    }

    def __init__(self, master) -> None:
        super().__init__(master, corner_radius=10, fg_color=self.PALETTE["muted"][0], height=44)
        self._label = ctk.CTkLabel(
            self,
            text="",
            text_color=self.PALETTE["muted"][1],
            font=ctk.CTkFont(size=13, weight="bold"),
        )
        self._label.pack(padx=14, pady=10, anchor="w")
        self._after_id: Optional[str] = None

    def show(self, message: str, kind: str = "info", auto_clear_ms: int = 0) -> None:
        bg, fg = self.PALETTE.get(kind, self.PALETTE["info"])
        self.configure(fg_color=bg)
        self._label.configure(text=message, text_color=fg)
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        if auto_clear_ms > 0:
            self._after_id = self.after(auto_clear_ms, self.clear)

    def clear(self) -> None:
        bg, fg = self.PALETTE["muted"]
        self.configure(fg_color=bg)
        self._label.configure(text="", text_color=fg)
        self._after_id = None


class Card(ctk.CTkFrame):
    def __init__(self, master, title: Optional[str] = None, **kwargs) -> None:
        super().__init__(master, corner_radius=12, **kwargs)
        if title:
            ctk.CTkLabel(
                self,
                text=title,
                font=ctk.CTkFont(size=15, weight="bold"),
            ).pack(anchor="w", padx=18, pady=(14, 6))


def confirm(parent, title: str, message: str, on_yes: Callable[[], None]) -> None:
    """Tiny modal confirm dialog using customtkinter."""
    dlg = ctk.CTkToplevel(parent)
    dlg.title(title)
    dlg.geometry("420x180")
    dlg.transient(parent)
    dlg.grab_set()

    ctk.CTkLabel(dlg, text=title, font=ctk.CTkFont(size=15, weight="bold")).pack(
        pady=(18, 6), padx=18, anchor="w"
    )
    ctk.CTkLabel(dlg, text=message, wraplength=380, justify="left").pack(
        padx=18, pady=(0, 18), anchor="w"
    )

    btns = ctk.CTkFrame(dlg, fg_color="transparent")
    btns.pack(side="bottom", pady=10)
    ctk.CTkButton(btns, text="Cancel", width=110, command=dlg.destroy).pack(side="left", padx=8)

    def _yes() -> None:
        dlg.destroy()
        on_yes()

    ctk.CTkButton(btns, text="Confirm", width=110, fg_color="#a02020",
                  hover_color="#7a1818", command=_yes).pack(side="left", padx=8)
