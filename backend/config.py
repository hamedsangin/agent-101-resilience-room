from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

# Base directory for backend package.
BASE_DIR = Path(__file__).resolve().parent

# Root project directory.
ROOT_DIR = BASE_DIR.parent

# Load .env files
load_dotenv(ROOT_DIR / ".env")
load_dotenv(BASE_DIR / ".env")

# Path to constitution.yaml
CONSTITUTION_PATH = Path(os.getenv("CONSTITUTION_PATH", str(ROOT_DIR / "constitution.yaml")))

# SQLite DB path can be overridden from environment.
DB_PATH = Path(os.getenv("SQLITE_DB_PATH", str(BASE_DIR / "database" / "app.db")))

# OpenRouter configuration
OPENROUTER_API_KEY = (
    os.getenv("OPENROUTER_API_KEY")
    or os.getenv("openrouterAPIKey")
    or os.getenv("OPENROUTER_KEY")
    or ""
)
OPENROUTER_BASE_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "google/gemini-2.5-flash")
OPENROUTER_MAX_TOKENS = int(os.getenv("OPENROUTER_MAX_TOKENS", "4096"))

# Scenario simulation overlays
HEATWAVE_PEAK_C = float(os.getenv("HEATWAVE_PEAK_C", "36.5"))
