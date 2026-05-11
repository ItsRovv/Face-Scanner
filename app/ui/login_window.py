"""Admin login window. Doubles as the first-run setup screen."""
from __future__ import annotations

from typing import Callable

import customtkinter as ctk

import config
from app.security import SecurityManager


class LoginWindow(ctk.CTk):
    def __init__(self, security: SecurityManager, on_success: Callable[[], None]) -> None:
        super().__init__()
        self.security = security
        self.on_success = on_success

        self.title(f"{config.APP_NAME} - Sign In")
        self.geometry("520x520")
        self.resizable(False, False)
        self.minsize(480, 480)

        self._build_ui()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        outer = ctk.CTkFrame(self, corner_radius=0)
        outer.pack(fill="both", expand=True)

        header = ctk.CTkFrame(outer, fg_color="transparent")
        header.pack(pady=(40, 10))
        ctk.CTkLabel(
            header,
            text="Face Scanner",
            font=ctk.CTkFont(size=28, weight="bold"),
        ).pack()
        ctk.CTkLabel(
            header,
            text="Employee Time Sheet  ·  Secure Local Storage",
            font=ctk.CTkFont(size=13),
            text_color=("#444", "#aaa"),
        ).pack(pady=(2, 0))

        self.card = ctk.CTkFrame(outer, corner_radius=14)
        self.card.pack(padx=40, pady=20, fill="x")

        if self.security.initialized:
            self._build_login_form()
        else:
            self._build_setup_form()

        ctk.CTkLabel(
            outer,
            text=f"v{config.APP_VERSION}  ·  Local-first, encrypted at rest",
            font=ctk.CTkFont(size=11),
            text_color=("#666", "#888"),
        ).pack(side="bottom", pady=12)

    def _build_login_form(self) -> None:
        ctk.CTkLabel(
            self.card,
            text="Admin Sign In",
            font=ctk.CTkFont(size=18, weight="bold"),
        ).pack(pady=(20, 4))
        ctk.CTkLabel(
            self.card,
            text="Enter your administrator password to unlock the app.",
            font=ctk.CTkFont(size=12),
            text_color=("#444", "#aaa"),
        ).pack(pady=(0, 18))

        self.pw_entry = ctk.CTkEntry(self.card, placeholder_text="Password", show="•", width=320, height=38)
        self.pw_entry.pack(padx=24, pady=6)
        self.pw_entry.bind("<Return>", lambda _e: self._login())

        self.message = ctk.CTkLabel(self.card, text="", text_color="#d97757")
        self.message.pack(pady=(6, 0))

        ctk.CTkButton(
            self.card,
            text="Sign In",
            command=self._login,
            width=320,
            height=42,
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(padx=24, pady=20)

        self.after(150, self.pw_entry.focus_set)

    def _build_setup_form(self) -> None:
        ctk.CTkLabel(
            self.card,
            text="Create Admin Account",
            font=ctk.CTkFont(size=18, weight="bold"),
        ).pack(pady=(20, 4))
        ctk.CTkLabel(
            self.card,
            text=(
                "This is the first run. Create the password that will\n"
                "protect every employee's biometric data on this PC."
            ),
            font=ctk.CTkFont(size=12),
            text_color=("#444", "#aaa"),
            justify="center",
        ).pack(pady=(0, 16))

        self.pw_entry = ctk.CTkEntry(self.card, placeholder_text="New password", show="•", width=320, height=38)
        self.pw_entry.pack(padx=24, pady=6)

        self.pw2_entry = ctk.CTkEntry(self.card, placeholder_text="Confirm password", show="•", width=320, height=38)
        self.pw2_entry.pack(padx=24, pady=6)
        self.pw2_entry.bind("<Return>", lambda _e: self._setup())

        ctk.CTkLabel(
            self.card,
            text=f"Minimum {config.MIN_ADMIN_PASSWORD_LEN} characters. Cannot be recovered if lost.",
            font=ctk.CTkFont(size=11),
            text_color=("#666", "#888"),
        ).pack(pady=(2, 6))

        self.message = ctk.CTkLabel(self.card, text="", text_color="#d97757")
        self.message.pack(pady=(2, 0))

        ctk.CTkButton(
            self.card,
            text="Create Account",
            command=self._setup,
            width=320,
            height=42,
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(padx=24, pady=18)

        self.after(150, self.pw_entry.focus_set)

    # --------------------------------------------------------------- handlers
    def _login(self) -> None:
        password = self.pw_entry.get()
        if not password:
            self.message.configure(text="Enter a password.")
            return
        if self.security.authenticate(password):
            self.security.audit("login", "admin signed in")
            self.destroy()
            self.on_success()
        else:
            self.message.configure(text="Incorrect password.")
            self.pw_entry.delete(0, "end")

    def _setup(self) -> None:
        pw = self.pw_entry.get()
        pw2 = self.pw2_entry.get()
        if pw != pw2:
            self.message.configure(text="Passwords do not match.")
            return
        if len(pw) < config.MIN_ADMIN_PASSWORD_LEN:
            self.message.configure(
                text=f"Password must be at least {config.MIN_ADMIN_PASSWORD_LEN} characters."
            )
            return
        try:
            self.security.initialize(pw)
        except Exception as exc:
            self.message.configure(text=f"Setup failed: {exc}")
            return
        if self.security.authenticate(pw):
            self.security.audit("setup", "admin account created")
            self.destroy()
            self.on_success()
        else:
            self.message.configure(text="Setup completed but auth failed - try restarting.")
