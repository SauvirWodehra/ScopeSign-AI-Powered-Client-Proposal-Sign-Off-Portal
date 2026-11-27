"""Passwords, browser sessions and workspace API tokens (stdlib only)."""
import base64
import datetime as dt
import hashlib
import hmac
import secrets
from typing import Optional

from . import config
from .store import Store
from .util import now_iso

PBKDF2_ITERATIONS = 100_000


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        PBKDF2_ITERATIONS,
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(digest).decode("ascii"),
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt_b64, digest_b64 = stored.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
    except (ValueError, TypeError):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
    return hmac.compare_digest(actual, expected)


def new_api_token() -> str:
    return "ss_" + secrets.token_urlsafe(24)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ---- workspaces -----------------------------------------------------------

def create_workspace(store: Store, name: str, email: str, password: str) -> dict:
    return store.insert("workspaces", {
        "name": name,
        "email": email.lower().strip(),
        "password_hash": hash_password(password),
        "api_token": new_api_token(),
        "created_at": now_iso(),
    })


def get_workspace_by_email(store: Store, email: str) -> Optional[dict]:
    return store.select_one("workspaces", {"email": email.lower().strip()})


def get_workspace_by_id(store: Store, workspace_id: int) -> Optional[dict]:
    return store.select_one("workspaces", {"id": workspace_id})


def get_workspace_by_api_token(store: Store, token: Optional[str]) -> Optional[dict]:
    if not token:
        return None
    return store.select_one("workspaces", {"api_token": token.strip()})


def rotate_api_token(store: Store, workspace_id: int) -> str:
    token = new_api_token()
    store.update("workspaces", {"id": workspace_id}, {"api_token": token})
    return token


def workspace_public(row: dict) -> dict:
    return {"id": row["id"], "name": row["name"], "email": row["email"]}


# ---- sessions -------------------------------------------------------------

def create_session(store: Store, workspace_id: int) -> str:
    token = secrets.token_urlsafe(32)
    expires = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=config.SESSION_DAYS)
    store.insert("sessions", {
        "token_hash": _token_hash(token),
        "workspace_id": workspace_id,
        "expires_at": expires.isoformat(),
    })
    # Opportunistic cleanup of expired sessions.
    store.delete("sessions", {"expires_at": ("lt", now_iso())})
    return token


def get_workspace_by_session(store: Store, token: Optional[str]) -> Optional[dict]:
    if not token:
        return None
    session = store.select_one("sessions", {"token_hash": _token_hash(token), "expires_at": ("gt", now_iso())})
    if not session:
        return None
    return get_workspace_by_id(store, session["workspace_id"])


def delete_session(store: Store, token: Optional[str]) -> None:
    if token:
        store.delete("sessions", {"token_hash": _token_hash(token)})
