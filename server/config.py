"""Runtime configuration, read from environment / .env."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


DATA_DIR = Path(os.getenv("AAROGYA_DATA_DIR") or (ROOT / "data"))   # override only for isolated test sandboxes
KNOWLEDGE_DIR = DATA_DIR / "knowledge"          # synthetic hospital dataset (CSV / JSON)
METRICS_DB = Path(os.getenv("METRICS_DB", str(DATA_DIR / "metrics.db")))
WEB_DIR = ROOT / "web"

# --- Gemini -------------------------------------------------------------------
# Gemini Developer API: set GEMINI_API_KEY.
# Google Cloud Vertex AI: set GOOGLE_GENAI_USE_VERTEXAI=true, GOOGLE_CLOUD_PROJECT,
# GOOGLE_CLOUD_LOCATION and use Application Default Credentials.
USE_VERTEX = _bool("GOOGLE_GENAI_USE_VERTEXAI", False)
API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
GCP_PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT")
GCP_LOCATION = os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1")
GEMINI_API_VERSION = os.getenv("GEMINI_API_VERSION", "v1beta")

LIVE_MODEL = os.getenv("LIVE_MODEL", "gemini-3.8-live")
VOICE_NAME = os.getenv("VOICE_NAME", "Kore")
# How async tool results are voiced: WHEN_IDLE | INTERRUPT | SILENT, or empty to omit.
TOOL_SCHEDULING = os.getenv("TOOL_SCHEDULING", "WHEN_IDLE").strip()

# --- Accounts & sessions ------------------------------------------------------------------
# The initial Super Admin is created once (on first start) from these values. The defaults are the synthetic demo
# environment's credentials (admin / 12345); set your own in .env for anything beyond a demo.
INITIAL_ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin").strip()
INITIAL_ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "12345")
ADMIN_FORCE_PASSWORD_CHANGE = _bool("ADMIN_FORCE_PASSWORD_CHANGE", False)
# Initial password for doctor demo logins and doctor accounts created by the Super Admin (change forced at first login).
DEFAULT_DOCTOR_PASSWORD = os.getenv("DEFAULT_DOCTOR_PASSWORD", "12345")
SEED_DOCTOR_ACCOUNTS = _bool("SEED_DOCTOR_ACCOUNTS", True)       # demo logins doc0001@example.com ... for the dataset's doctors
SESSION_HOURS = float(os.getenv("SESSION_HOURS", "12"))             # absolute session lifetime
SESSION_IDLE_MINUTES = float(os.getenv("SESSION_IDLE_MINUTES", "120"))
# There is no e-mail service in this project: doctor e-mails stay "pending verification" and password resets are
# handled by the Super Admin. (No SMTP settings are read.)

# --- Cost meter (USD per 1M tokens; verify against current Google pricing) ------
PRICE_AUDIO_IN = float(os.getenv("PRICE_AUDIO_IN", "3.00"))
PRICE_AUDIO_OUT = float(os.getenv("PRICE_AUDIO_OUT", "12.00"))
PRICE_TEXT_IN = float(os.getenv("PRICE_TEXT_IN", "0.75"))
PRICE_TEXT_OUT = float(os.getenv("PRICE_TEXT_OUT", "4.50"))
USD_INR = float(os.getenv("USD_INR", "88"))


def has_credentials() -> bool:
    return bool(API_KEY) or (USE_VERTEX and bool(GCP_PROJECT))


def make_client():
    from google import genai

    if USE_VERTEX:
        return genai.Client(vertexai=True, project=GCP_PROJECT, location=GCP_LOCATION)
    # The Live API WebSocket is served on v1beta for the Gemini Developer API; the SDK's
    # default (v1) returns HTTP 404 at the handshake.
    return genai.Client(api_key=API_KEY, http_options={"api_version": GEMINI_API_VERSION})
