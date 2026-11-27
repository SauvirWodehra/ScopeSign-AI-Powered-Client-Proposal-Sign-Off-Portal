"""HTTP layer: pages, JSON API, public (client) endpoints and the /mcp endpoint.

One http.server process serves everything, so the dashboard and the MCP tools
always see the same database.
"""
import datetime as dt
import json
import mimetypes
import re
import sys
import traceback
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

from . import auth, config, mcp, proposals
from .proposals import ValidationError
from .store import StoreError


class HttpError(Exception):
    def __init__(self, status: int, message: str, errors: Optional[List[str]] = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.errors = errors or [message]


ROUTES: List[Tuple[str, Any, Callable]] = []


def route(method: str, pattern: str):
    def decorator(fn):
        ROUTES.append((method, re.compile(pattern), fn))
        return fn
    return decorator


MCP_CORS_HEADERS = [
    ("Access-Control-Allow-Origin", "*"),
    ("Access-Control-Allow-Methods", "POST, GET, DELETE, OPTIONS"),
    ("Access-Control-Allow-Headers", "Content-Type, Authorization, Accept, Mcp-Session-Id, MCP-Protocol-Version, Last-Event-ID"),
    ("Access-Control-Expose-Headers", "Mcp-Session-Id"),
    ("Access-Control-Max-Age", "86400"),
]


class AppServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, store):
        super().__init__(address, handler)
        self.store = store


class AppHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ScopeSign/" + config.APP_VERSION
    sys_version = ""

    # ------------------------------------------------------------------ plumbing
    @property
    def store(self):
        return self.server.store

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def do_OPTIONS(self):
        self._dispatch("OPTIONS")

    def _dispatch(self, method: str) -> None:
        parts = urlsplit(self.path)
        self.route_path = parts.path
        self.query = parse_qs(parts.query)
        self._workspace_loaded = False
        self._workspace = None
        try:
            self.body = self._read_body()
            for m, rx, fn in ROUTES:
                if m != method:
                    continue
                match = rx.fullmatch(self.route_path)
                if match:
                    fn(self, match)
                    return
            raise HttpError(404, "Not found")
        except HttpError as e:
            self.send_json(e.status, {"error": e.message, "errors": e.errors})
        except ValidationError as e:
            self.send_json(400, {"error": e.errors[0], "errors": e.errors})
        except StoreError as e:
            print("[db] {}".format(e), file=sys.stderr)
            self.send_json(503, {"error": str(e)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc()
            self.send_json(500, {"error": "Internal server error"})

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return b""
        if length > config.MAX_BODY_BYTES:
            self.close_connection = True
            raise HttpError(413, "Request body too large")
        return self.rfile.read(length)

    def log_message(self, fmt, *args):  # quieter, timestamped access log
        stamp = dt.datetime.now().strftime("%H:%M:%S")
        sys.stderr.write("[{}] {}\n".format(stamp, fmt % args))

    # ------------------------------------------------------------------ responses
    def _send(self, status: int, content_type: Optional[str], data: bytes, headers=None) -> None:
        self.send_response(status)
        if content_type:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for key, value in headers or []:
            self.send_header(key, value)
        self.end_headers()
        if data:
            self.wfile.write(data)

    def send_json(self, status: int, obj: Any, headers=None) -> None:
        self._send(status, "application/json; charset=utf-8", json.dumps(obj).encode("utf-8"), headers)

    def send_empty(self, status: int, headers=None) -> None:
        self._send(status, None, b"", headers)

    def send_file(self, path, content_type: Optional[str] = None) -> None:
        if not path.is_file():
            raise HttpError(404, "Not found")
        ctype = content_type or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        self._send(200, ctype, path.read_bytes(), [("Cache-Control", "no-cache")])

    def redirect(self, location: str) -> None:
        self._send(302, None, b"", [("Location", location)])

    # ------------------------------------------------------------------ helpers
    def json_body(self) -> Dict[str, Any]:
        if not self.body:
            return {}
        try:
            data = json.loads(self.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise HttpError(400, "Request body must be valid JSON")
        if not isinstance(data, dict):
            raise HttpError(400, "Request body must be a JSON object")
        return data

    def cookie(self, name: str) -> Optional[str]:
        jar = SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
        except Exception:
            return None
        return jar[name].value if name in jar else None

    def base_url(self) -> str:
        if config.BASE_URL:
            return config.BASE_URL
        proto = self.headers.get("X-Forwarded-Proto", "http").split(",")[0].strip() or "http"
        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "{}:{}".format(config.HOST, config.PORT)
        return "{}://{}".format(proto, host.split(",")[0].strip())

    def current_workspace(self) -> Optional[dict]:
        if not self._workspace_loaded:
            self._workspace = auth.get_workspace_by_session(self.store, self.cookie(config.SESSION_COOKIE))
            self._workspace_loaded = True
        return self._workspace

    def require_workspace(self) -> dict:
        workspace = self.current_workspace()
        if not workspace:
            raise HttpError(401, "Please log in")
        return workspace

    def owned_proposal(self, proposal_id: str) -> Tuple[dict, dict]:
        workspace = self.require_workspace()
        row = proposals.get(self.store, workspace["id"], int(proposal_id))
        if not row:
            raise HttpError(404, "Proposal not found")
        return workspace, row

    @staticmethod
    def session_cookie(token: str, max_age: int) -> Tuple[str, str]:
        return ("Set-Cookie", "{}={}; Path=/; HttpOnly; SameSite=Lax; Max-Age={}".format(config.SESSION_COOKIE, token, max_age))


# ======================================================================= pages

@route("GET", r"/")
def page_dashboard(h: AppHandler, m):
    if not h.current_workspace():
        return h.redirect("/login")
    h.send_file(config.WEB_DIR / "dashboard.html")


@route("GET", r"/login")
def page_login(h: AppHandler, m):
    if h.current_workspace():
        return h.redirect("/")
    h.send_file(config.WEB_DIR / "login.html")


@route("GET", r"/edit/(\d+)")
def page_editor(h: AppHandler, m):
    if not h.current_workspace():
        return h.redirect("/login?next=" + h.route_path)
    h.send_file(config.WEB_DIR / "editor.html")


@route("GET", r"/p/([A-Za-z0-9\-]+)")
def page_public(h: AppHandler, m):
    h.send_file(config.WEB_DIR / "public.html")


@route("GET", r"/assets/([A-Za-z0-9_\-./]+)")
def static_asset(h: AppHandler, m):
    root = (config.WEB_DIR / "assets").resolve()
    target = (root / m.group(1)).resolve()
    if root not in target.parents:
        raise HttpError(404, "Not found")
    h.send_file(target)


@route("GET", r"/favicon.ico")
def favicon(h: AppHandler, m):
    h.send_empty(204)


@route("GET", r"/health")
def health(h: AppHandler, m):
    h.send_json(200, {"ok": True, "app": config.APP_NAME, "version": config.APP_VERSION, "database": h.store.describe()})


# ======================================================================= auth api

@route("POST", r"/api/login")
def api_login(h: AppHandler, m):
    data = h.json_body()
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")
    workspace = auth.get_workspace_by_email(h.store, email) if email else None
    if not workspace or not auth.verify_password(password, workspace["password_hash"]):
        raise HttpError(401, "Wrong email or password")
    token = auth.create_session(h.store, workspace["id"])
    h.send_json(200, {"workspace": auth.workspace_public(workspace)},
                [h.session_cookie(token, config.SESSION_DAYS * 86400)])


@route("POST", r"/api/logout")
def api_logout(h: AppHandler, m):
    auth.delete_session(h.store, h.cookie(config.SESSION_COOKIE))
    h.send_json(200, {"ok": True}, [h.session_cookie("", 0)])


@route("GET", r"/api/me")
def api_me(h: AppHandler, m):
    workspace = h.require_workspace()
    h.send_json(200, {"workspace": auth.workspace_public(workspace)})


def _connect_info(h: AppHandler, workspace: dict) -> Dict[str, Any]:
    base = h.base_url()
    bridge = str(config.ROOT / "mcp_stdio.py")
    token = workspace["api_token"]
    return {
        "workspace": auth.workspace_public(workspace),
        "mcp_url": base + "/mcp",
        "mcp_url_with_token": "{}/mcp/{}".format(base, token),
        "token": token,
        "auth_header": "Authorization: Bearer " + token,
        "stdio_bridge_path": bridge,
        "claude_desktop_config": {
            "mcpServers": {
                "scopesign": {
                    "command": "python3",
                    "args": [bridge, "--url", base + "/mcp", "--token", token],
                }
            }
        },
        "database": h.store.describe(),
    }


@route("GET", r"/api/connect-info")
def api_connect_info(h: AppHandler, m):
    h.send_json(200, _connect_info(h, h.require_workspace()))


@route("POST", r"/api/connect-info/rotate")
def api_rotate_token(h: AppHandler, m):
    workspace = h.require_workspace()
    auth.rotate_api_token(h.store, workspace["id"])
    h.send_json(200, _connect_info(h, auth.get_workspace_by_id(h.store, workspace["id"])))


# ======================================================================= proposals api (owner)

@route("GET", r"/api/proposals")
def api_list_proposals(h: AppHandler, m):
    workspace = h.require_workspace()
    status = (h.query.get("status") or [None])[0]
    rows = proposals.list_for_workspace(h.store, workspace["id"], status)
    activity = proposals.activity_for(h.store, [r["id"] for r in rows])
    base = h.base_url()
    items = [proposals.to_api(r, base, comments_count=activity[r["id"]]["comments_count"],
                              decision=activity[r["id"]]["decision"]) for r in rows]
    h.send_json(200, {"proposals": items})


@route("POST", r"/api/proposals")
def api_create_proposal(h: AppHandler, m):
    workspace = h.require_workspace()
    data = h.json_body()
    if data:
        row = proposals.create(h.store, workspace["id"], data, source="manual")
    else:
        row = proposals.create_blank(h.store, workspace["id"])
    h.send_json(201, proposals.to_api(row, h.base_url(), comments=[]))


def _full(h: AppHandler, row: dict) -> Dict[str, Any]:
    return proposals.to_api(row, h.base_url(), comments=proposals.comments_for(h.store, row["id"]),
                            decision=proposals.latest_decision(h.store, row["id"]))


@route("GET", r"/api/proposals/(\d+)")
def api_get_proposal(h: AppHandler, m):
    _, row = h.owned_proposal(m.group(1))
    h.send_json(200, _full(h, row))


@route("PUT", r"/api/proposals/(\d+)")
def api_update_proposal(h: AppHandler, m):
    _, row = h.owned_proposal(m.group(1))
    updated = proposals.update(h.store, row, h.json_body())
    h.send_json(200, _full(h, updated))


@route("DELETE", r"/api/proposals/(\d+)")
def api_delete_proposal(h: AppHandler, m):
    _, row = h.owned_proposal(m.group(1))
    proposals.delete(h.store, row)
    h.send_json(200, {"ok": True})


# ======================================================================= public api (clients, no login)

def _public_payload(h: AppHandler, row: dict) -> Dict[str, Any]:
    workspace = auth.get_workspace_by_id(h.store, row["workspace_id"])
    api = _full(h, row)
    for key in ("edit_url", "source"):
        api.pop(key, None)
    api["prepared_by"] = workspace["name"] if workspace else ""
    return api


@route("GET", r"/api/public/([A-Za-z0-9\-]+)")
def api_public_get(h: AppHandler, m):
    row = proposals.get_public(h.store, m.group(1))
    if not row:
        raise HttpError(404, "This proposal is not available. It may not be published yet.")
    viewer = h.current_workspace()
    if not viewer or viewer["id"] != row["workspace_id"]:  # don't count the owner's own previews
        proposals.record_view(h.store, row)
        row["view_count"] = int(row.get("view_count") or 0) + 1
    h.send_json(200, _public_payload(h, row))


@route("POST", r"/api/public/([A-Za-z0-9\-]+)/comments")
def api_public_comment(h: AppHandler, m):
    row = proposals.get_public(h.store, m.group(1))
    if not row:
        raise HttpError(404, "This proposal is not available.")
    comment = proposals.add_comment(h.store, row, h.json_body())
    h.send_json(201, {"comment": proposals.comment_to_api(comment)})


@route("POST", r"/api/public/([A-Za-z0-9\-]+)/decision")
def api_public_decision(h: AppHandler, m):
    row = proposals.get_public(h.store, m.group(1))
    if not row:
        raise HttpError(404, "This proposal is not available.")
    proposals.record_decision(h.store, row, h.json_body())
    fresh = proposals.get_public(h.store, m.group(1))
    h.send_json(200, _public_payload(h, fresh))


# ======================================================================= MCP endpoint

MCP_PATH = r"/mcp(?:/([A-Za-z0-9_\-]+))?/?"


def _mcp_token(h: AppHandler, m) -> Optional[str]:
    if m.group(1):
        return m.group(1)
    header = h.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return None


@route("POST", MCP_PATH)
def mcp_post(h: AppHandler, m):
    workspace = auth.get_workspace_by_api_token(h.store, _mcp_token(h, m))
    if not workspace:
        body = mcp._error(None, -32001, "Unauthorized: send your ScopeSign workspace token as "
                                        "'Authorization: Bearer <token>' or use the /mcp/<token> URL "
                                        "(both shown under 'Connect to Claude' in the dashboard).")
        return h.send_json(401, body, MCP_CORS_HEADERS + [("WWW-Authenticate", 'Bearer realm="ScopeSign"')])
    try:
        payload = json.loads(h.body.decode("utf-8")) if h.body else None
    except (ValueError, UnicodeDecodeError):
        return h.send_json(400, mcp._error(None, -32700, "Parse error: body is not valid JSON"), MCP_CORS_HEADERS)
    if payload is None:
        return h.send_json(400, mcp._error(None, -32600, "Empty request body"), MCP_CORS_HEADERS)
    ctx = mcp.Context(h.store, workspace, h.base_url())
    status, response = mcp.handle_payload(payload, ctx)
    if response is None:
        return h.send_empty(status, MCP_CORS_HEADERS)
    h.send_json(status, response, MCP_CORS_HEADERS)


@route("GET", MCP_PATH)
def mcp_get(h: AppHandler, m):
    # We don't offer a server-initiated SSE stream; the spec allows 405 here.
    h.send_json(405, mcp._error(None, -32000, "Method Not Allowed: this MCP server only accepts POST (Streamable HTTP, JSON responses)."),
                MCP_CORS_HEADERS + [("Allow", "POST, OPTIONS")])


@route("DELETE", MCP_PATH)
def mcp_delete(h: AppHandler, m):
    h.send_json(405, mcp._error(None, -32000, "Method Not Allowed: this server is stateless, there is no session to end."),
                MCP_CORS_HEADERS + [("Allow", "POST, OPTIONS")])


@route("OPTIONS", MCP_PATH)
def mcp_options(h: AppHandler, m):
    h.send_empty(204, MCP_CORS_HEADERS)
