"""Runtime configuration.

Values come from (highest priority first): real environment variables, the .env
file at the project root, then the defaults below. The .env file is the ONLY
place you need to paste anything (Supabase URL + key).
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
DATA_DIR = ROOT / "data"
ENV_FILE = ROOT / ".env"


def _load_env_file(path: Path) -> None:
    """Minimal KEY=VALUE loader so no third-party dotenv package is needed."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_env_file(ENV_FILE)

APP_NAME = "ScopeSign"
APP_VERSION = "0.1.0"

# On hosting platforms (Render, Railway, …) PORT is always injected.
# Default to 0.0.0.0 when PORT is present so the port-scan passes without
# needing an explicit SCOPESIGN_HOST env var.
HOST = os.environ.get("SCOPESIGN_HOST", "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
# Hosting platforms (Render, Railway, ...) inject PORT; honour it when present.
PORT = int(os.environ.get("SCOPESIGN_PORT") or os.environ.get("PORT") or "8000")

# ---- Database ---------------------------------------------------------------
# Supabase (used when both are set). Paste them in .env, nothing else to install.
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "").strip()
# Local fallback when .env is empty: Python's built-in SQLite writes this file.
SQLITE_PATH = Path(os.environ.get("SCOPESIGN_DB", str(DATA_DIR / "scopesign.db")))

# Optional. When empty, links are built from the Host header of each request,
# so the app also works behind a tunnel (ngrok etc.) without configuration.
BASE_URL = os.environ.get("SCOPESIGN_BASE_URL", "").rstrip("/")

# Pre-created test account (seeded on first start).
DEMO_WORKSPACE_NAME = "Demo Studio"
DEMO_EMAIL = "demo@example.com"
DEMO_PASSWORD = "demo1234"

SESSION_COOKIE = "ss_session"
SESSION_DAYS = 30
MAX_BODY_BYTES = 2 * 1024 * 1024
