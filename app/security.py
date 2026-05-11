"""Security: admin authentication, AES encryption of face data, audit log.

Architecture
------------
* On first run the admin sets a master password.
* A 32-byte master key is generated and encrypted with a key derived from the
  password (PBKDF2-HMAC-SHA256, 200k iterations, random 16-byte salt).
* The encrypted master key + bcrypt-hashed password are stored in
  ``data/secrets.json``.
* When the admin logs in, the master key is decrypted in-memory and used as a
  Fernet (AES-128 + HMAC) key to encrypt/decrypt face training samples.
* Logging out wipes the key from memory and forces re-authentication.
"""
from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import bcrypt
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

import config


def _derive_kek(password: str, salt: bytes) -> bytes:
    """Derive a Fernet-compatible key encryption key from password+salt."""
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=config.PBKDF2_ITERATIONS,
    )
    return base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))


@dataclass
class Session:
    user: str
    started_at: float
    last_activity: float

    def touch(self) -> None:
        self.last_activity = time.time()

    def is_expired(self, timeout_minutes: int) -> bool:
        return (time.time() - self.last_activity) > (timeout_minutes * 60)


class SecurityManager:
    """Handles admin auth + encryption of sensitive face data."""

    def __init__(self, secrets_path: Path = config.SECRETS_PATH) -> None:
        self.secrets_path = secrets_path
        self._fernet: Optional[Fernet] = None
        self._master_key: Optional[bytes] = None
        self._session: Optional[Session] = None

    # ------------------------------------------------------------------ state
    @property
    def initialized(self) -> bool:
        return self.secrets_path.exists()

    @property
    def authenticated(self) -> bool:
        if self._session is None:
            return False
        if self._session.is_expired(config.SESSION_TIMEOUT_MINUTES):
            self.logout()
            return False
        return True

    @property
    def session(self) -> Optional[Session]:
        return self._session

    def touch(self) -> None:
        if self._session is not None:
            self._session.touch()

    # -------------------------------------------------------- initial setup
    def initialize(self, password: str) -> None:
        if self.initialized:
            raise RuntimeError("Security store already initialized.")
        if len(password) < config.MIN_ADMIN_PASSWORD_LEN:
            raise ValueError(
                f"Password must be at least {config.MIN_ADMIN_PASSWORD_LEN} characters."
            )

        master_key = Fernet.generate_key()
        salt = os.urandom(16)
        kek = _derive_kek(password, salt)
        encrypted_master = Fernet(kek).encrypt(master_key)
        password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12))

        payload = {
            "version": 1,
            "password_hash": password_hash.decode("utf-8"),
            "salt": base64.b64encode(salt).decode("ascii"),
            "encrypted_master_key": encrypted_master.decode("ascii"),
            "created_at": int(time.time()),
        }
        self.secrets_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    # ----------------------------------------------------------- auth
    def authenticate(self, password: str) -> bool:
        if not self.initialized:
            return False
        try:
            payload = json.loads(self.secrets_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False

        if not bcrypt.checkpw(password.encode("utf-8"), payload["password_hash"].encode("utf-8")):
            return False

        salt = base64.b64decode(payload["salt"])
        kek = _derive_kek(password, salt)
        try:
            master_key = Fernet(kek).decrypt(payload["encrypted_master_key"].encode("ascii"))
        except InvalidToken:
            return False

        self._master_key = master_key
        self._fernet = Fernet(master_key)
        now = time.time()
        self._session = Session(user="admin", started_at=now, last_activity=now)
        return True

    def logout(self) -> None:
        self._fernet = None
        self._master_key = None
        self._session = None

    def change_password(self, old_password: str, new_password: str) -> bool:
        if not self.authenticated:
            return False
        if not self.authenticate(old_password):
            return False
        if len(new_password) < config.MIN_ADMIN_PASSWORD_LEN:
            raise ValueError(
                f"Password must be at least {config.MIN_ADMIN_PASSWORD_LEN} characters."
            )

        salt = os.urandom(16)
        kek = _derive_kek(new_password, salt)
        encrypted_master = Fernet(kek).encrypt(self._master_key)  # type: ignore[arg-type]
        password_hash = bcrypt.hashpw(new_password.encode("utf-8"), bcrypt.gensalt(rounds=12))

        payload = {
            "version": 1,
            "password_hash": password_hash.decode("utf-8"),
            "salt": base64.b64encode(salt).decode("ascii"),
            "encrypted_master_key": encrypted_master.decode("ascii"),
            "created_at": int(time.time()),
        }
        self.secrets_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return True

    # --------------------------------------------------- encryption helpers
    def encrypt_bytes(self, data: bytes) -> bytes:
        if self._fernet is None:
            raise RuntimeError("Not authenticated.")
        return self._fernet.encrypt(data)

    def decrypt_bytes(self, token: bytes) -> bytes:
        if self._fernet is None:
            raise RuntimeError("Not authenticated.")
        return self._fernet.decrypt(token)

    # ---------------------------------------------------------- audit log
    @staticmethod
    def audit(action: str, detail: str = "") -> None:
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] {action} :: {detail}\n"
        try:
            with open(config.AUDIT_LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line)
        except OSError:
            pass
