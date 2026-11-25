"""Runtime configuration, read from environment / .env."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


DATA_DIR = ROOT / "data"
KNOWLEDGE_DIR = DATA_DIR / "knowledge"
CACHE_DIR = DATA_DIR / ".cache"
DB_PATH = Path(os.getenv("SAATHI_DB", str(DATA_DIR / "saathi.db")))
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
EMBED_MODEL = os.getenv("EMBED_MODEL", "gemini-embedding-001")
EMBED_DIM = int(os.getenv("EMBED_DIM", "768"))
VOICE_NAME = os.getenv("VOICE_NAME", "Kore")
# How async tool results are voiced: WHEN_IDLE | INTERRUPT | SILENT, or empty to omit.
TOOL_SCHEDULING = os.getenv("TOOL_SCHEDULING", "WHEN_IDLE").strip()

# --- Trust & safety -----------------------------------------------------------
# When true, confirm_action only executes if the user's own transcribed speech
# (or an on-screen tap) contains an affirmation after the read-back.
STRICT_CONFIRM = _bool("STRICT_CONFIRM", True)

# --- Unit economics (USD per 1M tokens; verify against current Google pricing) --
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
