"""
config.py - every setting in one place.
Secrets and the current user come from the .env file (read once when the app starts).
"""

import os
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

load_dotenv()

# ---------- LLM ----------
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
LLM_TEMPERATURE = 0
LLM_TIMEOUT_SECONDS = 30
LLM_MAX_RETRIES = 2

# ---------- Calendar ----------
DB_PATH = "data/calendar.db"  # the existing database; the app never creates it
CURRENT_USER_EMAIL = (
    os.getenv("CURRENT_USER_EMAIL", "john.doe@example.com").strip().lower()
)
TIMEZONE = os.getenv("CALENDAR_TIMEZONE", "Asia/Kolkata")
MIN_DURATION_MINUTES = 5
MAX_DURATION_MINUTES = 8 * 60
MAX_TITLE_CHARS = 100

# ---------- Scheduling rules ----------
WORK_START = "08:00"  # earliest start of any meeting
WORK_END = "21:00"  # latest end of any meeting
MAX_DAYS_AHEAD = 365  # how far ahead meetings can be booked
MAX_SERIES = 8  # most separate meetings in one back-to-back request
SUGGEST_DAYS = 14  # how far ahead to search for a free time to suggest

# ---------- App ----------
MAX_QUESTION_CHARS = 500
HISTORY_DIR = "history"
SIDEBAR_DAYS = 7


def check_settings() -> str | None:
    """Return a readable problem, or None if everything looks fine."""
    if not LLM_API_KEY:
        return "LLM_API_KEY is missing. Copy .env.example to .env, add your key, then restart."
    if not LLM_BASE_URL.startswith(("http://", "https://")):
        return "LLM_BASE_URL must start with http:// or https://."
    if not LLM_MODEL:
        return "LLM_MODEL is empty. Set a model name in .env."
    try:
        ZoneInfo(TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        return f"Unknown time zone '{TIMEZONE}'."
    if not Path(DB_PATH).exists():
        return f"Database not found at {DB_PATH}. Create the tables once with schema.sql (see README)."
    return None
