"""Storage layer with two interchangeable backends (standard library only).

* SupabaseStore - talks to your Supabase project through its REST API (PostgREST)
  with urllib. Active when SUPABASE_URL and SUPABASE_KEY are set in .env.
* SqliteStore   - Python's built-in sqlite3 module writing data/scopesign.db.
  Automatic local fallback when .env is empty.

Both expose the same tiny API used by the rest of the app:

    select(table, filters, order, limit)   -> list[dict]
    select_one(table, filters, order)      -> dict | None
    insert(table, row)                     -> dict   (the stored row, with id)
    update(table, filters, values)         -> list[dict]
    delete(table, filters)                 -> None

`filters` is {column: value} for equality, or {column: (op, value)} with op in
eq, neq, gt, gte, lt, lte, in. `order` is a list of (column, "asc"|"desc").
"""
import json
import sqlite3
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlencode

from . import config

Filters = Optional[Dict[str, Any]]
Order = Optional[List[Tuple[str, str]]]

# Columns that hold JSON lists. Postgres stores them as jsonb natively; SQLite
# needs them serialised to text.
JSON_COLUMNS = {
    "proposals": ("scope", "timeline", "line_items"),
    "decisions": ("selected_items",),
}


class StoreError(Exception):
    """Raised for any database problem, with a message meant for humans."""


class Store:
    def describe(self) -> str:
        raise NotImplementedError

    def ping(self) -> None:
        """Verify the backend is usable; raise StoreError with instructions if not."""
        raise NotImplementedError

    def select(self, table: str, filters: Filters = None, order: Order = None,
               limit: Optional[int] = None) -> List[dict]:
        raise NotImplementedError

    def select_one(self, table: str, filters: Filters = None, order: Order = None) -> Optional[dict]:
        rows = self.select(table, filters, order, limit=1)
        return rows[0] if rows else None

    def insert(self, table: str, row: dict) -> dict:
        raise NotImplementedError

    def update(self, table: str, filters: Dict[str, Any], values: dict) -> List[dict]:
        raise NotImplementedError

    def delete(self, table: str, filters: Dict[str, Any]) -> None:
        raise NotImplementedError


def _split(spec: Any) -> Tuple[str, Any]:
    if isinstance(spec, tuple):
        return spec[0], spec[1]
    return "eq", spec


# ---------------------------------------------------------------------------
# Supabase (PostgREST over HTTPS)
# ---------------------------------------------------------------------------

class SupabaseStore(Store):
    def __init__(self, url: str, key: str):
        self.url = url.rstrip("/")
        self.rest = self.url + "/rest/v1/"
        self.headers = {
            "apikey": key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        # Legacy service_role keys are JWTs and are also accepted as a Bearer token.
        # New-format keys (sb_secret_...) are NOT JWTs and must only go in `apikey`.
        if key.startswith("eyJ"):
            self.headers["Authorization"] = "Bearer " + key

    def describe(self) -> str:
        host = self.url.split("//", 1)[-1]
        return "Supabase ({})".format(host)

    def ping(self) -> None:
        self.select("workspaces", limit=1)

    # -- http -------------------------------------------------------------
    def _request(self, method: str, table: str, query: Optional[dict] = None,
                 body: Any = None, prefer: Optional[str] = None) -> Any:
        url = self.rest + quote(table)
        if query:
            url += "?" + urlencode(query, quote_via=quote)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = dict(self.headers)
        if prefer:
            headers["Prefer"] = prefer
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            raise StoreError(self._friendly(e.code, e.read().decode("utf-8", "replace"), method, table))
        except urllib.error.URLError as e:
            reason = str(e.reason)
            hint = ""
            if "CERTIFICATE_VERIFY_FAILED" in reason:
                hint = " (Python cannot verify HTTPS certificates - on macOS with python.org Python run 'Install Certificates.command')"
            raise StoreError("Cannot reach Supabase at {}: {}{}".format(self.url, reason, hint))
        if not raw:
            return None
        return json.loads(raw.decode("utf-8"))

    def _friendly(self, code: int, raw: str, method: str, table: str) -> str:
        try:
            info = json.loads(raw)
            message = info.get("message") or raw
            pg_code = info.get("code") or ""
        except ValueError:
            message, pg_code = raw, ""
        if code == 401 or "Invalid API key" in message:
            return ("Supabase rejected the API key (HTTP 401). In .env set SUPABASE_KEY to the "
                    "'service_role' secret key (or an sb_secret_... key) from Project Settings -> API.")
        if code == 404 or pg_code == "PGRST205":
            return ("Supabase table '{}' does not exist yet. Open your project's SQL Editor, paste "
                    "supabase/setup.sql and click Run, then start the server again. ({})".format(table, message))
        return "Supabase {} {} failed with HTTP {}: {}".format(method, table, code, message)

    # -- query building ---------------------------------------------------
    @staticmethod
    def _pg_scalar(value: Any) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        if value is None:
            return "null"
        return str(value)

    def _query(self, filters: Filters, order: Order = None, limit: Optional[int] = None) -> dict:
        query: Dict[str, Any] = {}
        for col, spec in (filters or {}).items():
            op, val = _split(spec)
            if op == "in":
                parts = []
                for v in val:
                    s = self._pg_scalar(v)
                    if isinstance(v, str):
                        s = '"' + s.replace('"', '\\"') + '"'
                    parts.append(s)
                query[col] = "in.(" + ",".join(parts) + ")"
            elif op == "eq" and val is None:
                query[col] = "is.null"
            else:
                query[col] = "{}.{}".format(op, self._pg_scalar(val))
        if order:
            query["order"] = ",".join("{}.{}".format(c, d) for c, d in order)
        if limit is not None:
            query["limit"] = str(int(limit))
        return query

    # -- api --------------------------------------------------------------
    def select(self, table, filters=None, order=None, limit=None):
        query = {"select": "*"}
        query.update(self._query(filters, order, limit))
        return self._request("GET", table, query) or []

    def insert(self, table, row):
        rows = self._request("POST", table, body=row, prefer="return=representation")
        if not rows:
            raise StoreError("Supabase insert into {} returned no row".format(table))
        return rows[0]

    def update(self, table, filters, values):
        if not filters:
            raise StoreError("Refusing to update {} without filters".format(table))
        return self._request("PATCH", table, self._query(filters), body=values,
                             prefer="return=representation") or []

    def delete(self, table, filters):
        if not filters:
            raise StoreError("Refusing to delete from {} without filters".format(table))
        self._request("DELETE", table, self._query(filters))


# ---------------------------------------------------------------------------
# SQLite (local fallback)
# ---------------------------------------------------------------------------

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS workspaces (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    api_token     TEXT NOT NULL UNIQUE,
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash   TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    expires_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS proposals (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    slug         TEXT NOT NULL UNIQUE,
    title        TEXT NOT NULL,
    client_name  TEXT NOT NULL DEFAULT '',
    client_email TEXT NOT NULL DEFAULT '',
    summary      TEXT NOT NULL DEFAULT '',
    scope        TEXT NOT NULL DEFAULT '[]',
    timeline     TEXT NOT NULL DEFAULT '[]',
    line_items   TEXT NOT NULL DEFAULT '[]',
    terms        TEXT NOT NULL DEFAULT '',
    currency     TEXT NOT NULL DEFAULT 'USD',
    valid_until  TEXT,
    status       TEXT NOT NULL DEFAULT 'draft',
    source       TEXT NOT NULL DEFAULT 'manual',
    view_count   INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    published_at TEXT
);
CREATE TABLE IF NOT EXISTS comments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    proposal_id INTEGER NOT NULL REFERENCES proposals(id) ON DELETE CASCADE,
    author_name TEXT NOT NULL,
    body        TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    proposal_id    INTEGER NOT NULL REFERENCES proposals(id) ON DELETE CASCADE,
    decision       TEXT NOT NULL,
    signer_name    TEXT NOT NULL,
    signer_email   TEXT NOT NULL DEFAULT '',
    note           TEXT NOT NULL DEFAULT '',
    selected_items TEXT NOT NULL DEFAULT '[]',
    total          REAL NOT NULL DEFAULT 0,
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_proposals_workspace ON proposals(workspace_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_comments_proposal  ON comments(proposal_id, created_at);
CREATE INDEX IF NOT EXISTS idx_decisions_proposal ON decisions(proposal_id, created_at DESC);
"""

_SQL_OPS = {"eq": "=", "neq": "!=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}


class SqliteStore(Store):
    def __init__(self, path):
        self.path = str(path)

    def describe(self) -> str:
        return "SQLite file {} (local fallback - fill in .env to use Supabase)".format(self.path)

    def ping(self) -> None:
        config.SQLITE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.executescript(SQLITE_SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)  # autocommit
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    @staticmethod
    def _where(filters: Filters) -> Tuple[str, list]:
        if not filters:
            return "", []
        clauses, params = [], []
        for col, spec in filters.items():
            op, val = _split(spec)
            if op == "in":
                vals = list(val)
                if not vals:
                    clauses.append("0")
                    continue
                clauses.append("{} IN ({})".format(col, ",".join("?" * len(vals))))
                params.extend(vals)
            elif op == "eq" and val is None:
                clauses.append("{} IS NULL".format(col))
            else:
                clauses.append("{} {} ?".format(col, _SQL_OPS[op]))
                params.append(val)
        return " WHERE " + " AND ".join(clauses), params

    @staticmethod
    def _encode(table: str, values: dict) -> dict:
        out = dict(values)
        for col in JSON_COLUMNS.get(table, ()):
            if col in out and not isinstance(out[col], str):
                out[col] = json.dumps(out[col])
        return out

    @staticmethod
    def _decode(table: str, row: sqlite3.Row) -> dict:
        d = dict(row)
        for col in JSON_COLUMNS.get(table, ()):
            if isinstance(d.get(col), str):
                try:
                    d[col] = json.loads(d[col])
                except ValueError:
                    d[col] = []
        return d

    def select(self, table, filters=None, order=None, limit=None):
        where, params = self._where(filters)
        sql = "SELECT * FROM {}{}".format(table, where)
        if order:
            sql += " ORDER BY " + ", ".join("{} {}".format(c, d.upper()) for c, d in order)
        if limit is not None:
            sql += " LIMIT {}".format(int(limit))
        with self._conn() as conn:
            return [self._decode(table, r) for r in conn.execute(sql, params).fetchall()]

    def insert(self, table, row):
        values = self._encode(table, row)
        cols = list(values.keys())
        sql = "INSERT INTO {} ({}) VALUES ({})".format(table, ", ".join(cols), ", ".join("?" * len(cols)))
        with self._conn() as conn:
            cur = conn.execute(sql, [values[c] for c in cols])
            new_id = cur.lastrowid
            pk = "token_hash" if table == "sessions" else "id"
            key = values[pk] if pk == "token_hash" else new_id
            fetched = conn.execute("SELECT * FROM {} WHERE {} = ?".format(table, pk), (key,)).fetchone()
        return self._decode(table, fetched)

    def update(self, table, filters, values):
        if not filters:
            raise StoreError("Refusing to update {} without filters".format(table))
        encoded = self._encode(table, values)
        where, params = self._where(filters)
        sets = ", ".join("{} = ?".format(c) for c in encoded)
        with self._conn() as conn:
            conn.execute("UPDATE {} SET {}{}".format(table, sets, where), list(encoded.values()) + params)
        return self.select(table, filters)

    def delete(self, table, filters):
        if not filters:
            raise StoreError("Refusing to delete from {} without filters".format(table))
        where, params = self._where(filters)
        with self._conn() as conn:
            conn.execute("DELETE FROM {}{}".format(table, where), params)


# ---------------------------------------------------------------------------

def get_store() -> Store:
    if config.SUPABASE_URL and config.SUPABASE_KEY:
        if not config.SUPABASE_URL.startswith("https://"):
            raise StoreError("SUPABASE_URL should look like https://xxxx.supabase.co (got '{}')".format(config.SUPABASE_URL))
        return SupabaseStore(config.SUPABASE_URL, config.SUPABASE_KEY)
    return SqliteStore(config.SQLITE_PATH)
