"""Global configuration for the Face Scanner Time Tracker desktop app."""
from __future__ import annotations

from pathlib import Path

# ---------------------------------------------------------------------------
# Application metadata
# ---------------------------------------------------------------------------
APP_NAME = "Face Scanner Time Tracker"
APP_VERSION = "1.0.0"
APP_ORG = "Local"

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
FACES_DIR = DATA_DIR / "faces"
MODELS_DIR = DATA_DIR / "models"
EXPORTS_DIR = DATA_DIR / "exports"
LOGS_DIR = DATA_DIR / "logs"
ASSETS_DIR = BASE_DIR / "assets"

for _d in (DATA_DIR, FACES_DIR, MODELS_DIR, EXPORTS_DIR, LOGS_DIR, ASSETS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

LOCAL_DB_PATH = DATA_DIR / "app.db"
SECRETS_PATH = DATA_DIR / "secrets.json"
LBPH_MODEL_PATH = MODELS_DIR / "lbph.yml"
LABEL_MAP_PATH = MODELS_DIR / "labels.json"
ENV_PATH = BASE_DIR / ".env"
AUDIT_LOG_PATH = LOGS_DIR / "audit.log"

# ---------------------------------------------------------------------------
# Face recognition tunables
# ---------------------------------------------------------------------------
# LBPH: lower confidence == better match. <60 is typically a strong match.
FACE_CONFIDENCE_THRESHOLD = 65.0
FACE_SAMPLES_COUNT = 30
FACE_DETECTION_SCALE_FACTOR = 1.2
FACE_DETECTION_MIN_NEIGHBORS = 5
FACE_MIN_SIZE = (80, 80)
FACE_IMAGE_SIZE = (200, 200)

# Cooldown between scans for the same employee, prevents accidental
# double clock-in / clock-out.
SCAN_COOLDOWN_SECONDS = 60

# ---------------------------------------------------------------------------
# Time / pay calculation defaults
# ---------------------------------------------------------------------------
REGULAR_HOURS_PER_DAY = 8.0
DEFAULT_HOURLY_RATE = 15.00
DEFAULT_OVERTIME_RATE = 22.50
DEFAULT_SICK_RATE = 15.00
DEFAULT_HOLIDAY_RATE = 15.00
DEFAULT_VACATION_RATE = 15.00

# ---------------------------------------------------------------------------
# UI / theme
# ---------------------------------------------------------------------------
APP_THEME = "blue"          # CustomTkinter color theme: "blue" | "dark-blue" | "green"
APP_APPEARANCE = "dark"     # "dark" | "light" | "system"
APP_WINDOW_MIN = (1180, 720)

# ---------------------------------------------------------------------------
# Security
# ---------------------------------------------------------------------------
SESSION_TIMEOUT_MINUTES = 15
PBKDF2_ITERATIONS = 200_000
MIN_ADMIN_PASSWORD_LEN = 8
