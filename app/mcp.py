"""MCP (Model Context Protocol) server: JSON-RPC 2.0 messages for the Streamable HTTP transport.

Spec: https://modelcontextprotocol.io/specification - we implement `initialize`,
`ping`, `tools/list` and `tools/call` statelessly, so every HTTP POST is
self-contained and no session bookkeeping is needed.

There is NO AI in here. Claude does the thinking on the user's side and sends us
validated structured data; we store it and hand back links.
"""
import json
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import config, proposals
from .proposals import ValidationError
from .store import Store, StoreError
from .util import format_money

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2025-06-18"

SERVER_INFO = {"name": "scopesign", "title": "ScopeSign - client proposals", "version": config.APP_VERSION}

INSTRUCTIONS = (
    "ScopeSign turns call notes into client proposals that the owner reviews, publishes and "
    "shares as a public link where the client can toggle optional add-ons, comment and sign.\n"
    "Typical flow: 1) the user describes a client, a call or pastes notes; 2) you draft a complete "
    "proposal (summary written to the client, 3-6 scope items, a timeline, priced line items with "
    "realistic numbers, payment terms) and call create_proposal; 3) reply with the Edit link and the "
    "Public link that the tool returns. Leave `publish` false unless the user explicitly asks to publish. "
    "Use list_proposals / get_proposal before updating so you reference the right id. update_proposal "
    "replaces list fields (scope, timeline, line_items) entirely, so send the full new list."
)


class RpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


class ToolError(Exception):
    """A tool-level failure reported to the model with isError=true (so it can self-correct)."""


class Context:
    def __init__(self, store: Store, workspace: dict, base_url: str):
        self.store = store
        self.workspace = workspace
        self.base_url = base_url


# ---------------------------------------------------------------------------
# Tool schemas (JSON Schema). Clear descriptions = Claude formats inputs right first time.
# ---------------------------------------------------------------------------

SCOPE_ITEM = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "Short name of the deliverable, e.g. 'Discovery workshop'."},
        "description": {"type": "string", "description": "1-2 sentences on what is included."},
    },
    "required": ["title"],
}

TIMELINE_ITEM = {
    "type": "object",
    "properties": {
        "milestone": {"type": "string", "description": "What happens, e.g. 'Design approved'."},
        "when": {"type": "string", "description": "When it happens, e.g. 'Week 3' or '2026-02-14'."},
    },
    "required": ["milestone"],
}

LINE_ITEM = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "What is being charged for."},
        "description": {"type": "string", "description": "Optional detail shown under the name."},
        "quantity": {"type": "number", "description": "Defaults to 1. Use e.g. 6 for six months.", "default": 1},
        "unit_price": {"type": "number", "description": "Price per unit in the proposal currency (plain number, no symbols)."},
        "optional": {
            "type": "boolean",
            "default": False,
            "description": "true = an add-on the client can tick on the public page; it is excluded from the base total.",
        },
    },
    "required": ["name", "unit_price"],
}

PROPOSAL_FIELDS = {
    "title": {"type": "string", "description": "Proposal title, e.g. 'Website redesign for Acme Co'."},
    "client_name": {"type": "string", "description": "Client company or person the proposal is addressed to."},
    "client_email": {"type": "string", "description": "Client contact email, if known."},
    "summary": {
        "type": "string",
        "description": "Executive summary written to the client (2-5 sentences): their situation, what you propose, the outcome.",
    },
    "scope": {"type": "array", "items": SCOPE_ITEM, "description": "Deliverables / work included (3-6 items is typical)."},
    "timeline": {"type": "array", "items": TIMELINE_ITEM, "description": "Milestones in order."},
    "line_items": {
        "type": "array",
        "items": LINE_ITEM,
        "description": "Priced items. Mark nice-to-haves as optional so the client can choose them.",
    },
    "terms": {"type": "string", "description": "Payment terms, assumptions, revision policy, validity."},
    "currency": {"type": "string", "description": "3-letter ISO code, default USD.", "default": "USD"},
    "valid_until": {"type": "string", "description": "Quote expiry date as YYYY-MM-DD."},
}

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "create_proposal",
        "title": "Create proposal",
        "description": (
            "Create a new client proposal in the user's ScopeSign workspace from structured content you "
            "wrote. Returns the proposal id, an Edit-in-dashboard link for the owner and the Public link "
            "for the client. Created as a draft unless publish=true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": dict(PROPOSAL_FIELDS, publish={
                "type": "boolean",
                "default": False,
                "description": "Publish immediately so the public link works. Keep false so the owner can review first.",
            }),
            "required": ["title", "client_name", "summary", "scope", "line_items"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    },
    {
        "name": "list_proposals",
        "title": "List proposals",
        "description": "List the proposals in the workspace with status, totals, views, comment counts and links.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": list(proposals.STATUSES), "description": "Only this status."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            },
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "get_proposal",
        "title": "Get proposal",
        "description": (
            "Fetch one proposal in full - every field plus client activity (views, comments, approval / "
            "change request). Pass either id or slug."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "integer", "description": "Proposal id (from create_proposal or list_proposals)."},
                "slug": {"type": "string", "description": "The slug from the public URL, e.g. 'website-redesign-x7k2'."},
            },
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "update_proposal",
        "title": "Update proposal",
        "description": (
            "Change fields of an existing proposal, or publish/unpublish it with status. Only the fields "
            "you pass change; list fields (scope, timeline, line_items) are replaced entirely, so send the "
            "complete new list. Proposals the client already approved or declined cannot be edited from here."
        ),
        "inputSchema": {
            "type": "object",
            "properties": dict(
                {"id": {"type": "integer", "description": "Proposal id."}},
                **PROPOSAL_FIELDS,
                status={
                    "type": "string",
                    "enum": ["draft", "published"],
                    "description": "'published' makes the public link live; 'draft' hides it again.",
                },
            ),
            "required": ["id"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
]


# ---------------------------------------------------------------------------
# Tool implementations: each returns (text_for_the_model, structured_json)
# ---------------------------------------------------------------------------

def _bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "1")
    return bool(value)


def _int(value: Any, field: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ToolError("'{}' must be an integer (got {!r})".format(field, value))


def _compact(api: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": api["id"], "title": api["title"], "client_name": api["client_name"], "status": api["status"],
        "currency": api["currency"], "base_total": api["totals"]["base_total"],
        "optional_total": api["totals"]["optional_total"], "view_count": api["view_count"],
        "comments_count": api.get("comments_count", 0),
        "decision": (api["decision"] or {}).get("decision") if api.get("decision") else None,
        "updated_at": api["updated_at"], "edit_url": api["edit_url"], "public_url": api["public_url"],
    }


def _links(api: Dict[str, Any]) -> str:
    live_note = "" if api["status"] in ("published", "approved", "declined") else "  (goes live once published)"
    return "Edit in dashboard: {}\nPublic link: {}{}".format(api["edit_url"], api["public_url"], live_note)


def tool_create_proposal(args: Dict[str, Any], ctx: Context) -> Tuple[str, Dict[str, Any]]:
    publish = _bool(args.get("publish", False))
    data = {k: v for k, v in args.items() if k != "publish"}
    row = proposals.create(ctx.store, ctx.workspace["id"], data, source="claude", publish=publish)
    api = proposals.to_api(row, ctx.base_url, comments_count=0)
    text = (
        'Created proposal #{id} "{title}" for {client} - status: {status}.\n'
        "Base total: {total}{optional}\n\n{links}\n\n"
        "Next: the owner reviews pricing in the dashboard and clicks Publish (or ask me to publish it)."
    ).format(
        id=api["id"], title=api["title"], client=api["client_name"], status=api["status"],
        total=format_money(api["totals"]["base_total"], api["currency"]),
        optional=(" (+ {} in optional add-ons)".format(format_money(api["totals"]["optional_total"], api["currency"]))
                  if api["totals"]["optional_total"] else ""),
        links=_links(api),
    )
    if publish:
        text = text.replace("Next: the owner reviews pricing in the dashboard and clicks Publish (or ask me to publish it).",
                            "It is live now - share the public link with the client.")
    return text, api


def tool_list_proposals(args: Dict[str, Any], ctx: Context) -> Tuple[str, Dict[str, Any]]:
    status = args.get("status") or None
    if status and status not in proposals.STATUSES:
        raise ToolError("'status' must be one of: " + ", ".join(proposals.STATUSES))
    limit = min(max(_int(args.get("limit", 20), "limit"), 1), 100)
    rows = proposals.list_for_workspace(ctx.store, ctx.workspace["id"], status, limit)
    activity = proposals.activity_for(ctx.store, [r["id"] for r in rows])
    items = []
    for r in rows:
        act = activity[r["id"]]
        items.append(_compact(proposals.to_api(r, ctx.base_url, comments_count=act["comments_count"],
                                               decision=act["decision"])))
    if not items:
        return "No proposals yet in workspace '{}'.".format(ctx.workspace["name"]), {"proposals": []}
    lines = ["{} proposal(s) in workspace '{}':".format(len(items), ctx.workspace["name"]), ""]
    for it in items:
        lines.append('#{id} "{title}" - {client} - {status} - {total} - {views} views, {comments} comments\n'
                     '    edit: {edit}\n    public: {public}'.format(
                         id=it["id"], title=it["title"], client=it["client_name"], status=it["status"],
                         total=format_money(it["base_total"], it["currency"]), views=it["view_count"],
                         comments=it["comments_count"], edit=it["edit_url"], public=it["public_url"]))
    return "\n".join(lines), {"proposals": items}


def _find(args: Dict[str, Any], ctx: Context) -> Dict[str, Any]:
    row = None
    if args.get("id") not in (None, ""):
        row = proposals.get(ctx.store, ctx.workspace["id"], _int(args.get("id"), "id"))
    elif args.get("slug"):
        row = proposals.get_by_slug_for_workspace(ctx.store, ctx.workspace["id"], str(args["slug"]).strip())
    else:
        raise ToolError("Pass either 'id' or 'slug'. Use list_proposals to find them.")
    if not row:
        raise ToolError("No proposal with that id/slug in this workspace. Use list_proposals to see what exists.")
    return row


def tool_get_proposal(args: Dict[str, Any], ctx: Context) -> Tuple[str, Dict[str, Any]]:
    row = _find(args, ctx)
    api = proposals.to_api(row, ctx.base_url, comments=proposals.comments_for(ctx.store, row["id"]),
                           decision=proposals.latest_decision(ctx.store, row["id"]))
    return json.dumps(api, indent=2, ensure_ascii=False), api


def tool_update_proposal(args: Dict[str, Any], ctx: Context) -> Tuple[str, Dict[str, Any]]:
    row = _find({"id": args.get("id")}, ctx)
    if row["status"] in ("approved", "declined") and args.get("status") not in ("draft", "published"):
        raise ToolError("Proposal #{} was already {} by the client. Ask the owner to reopen it in the dashboard "
                        "(or set status to 'published' to reopen it).".format(row["id"], row["status"]))
    data = {k: v for k, v in args.items() if k != "id"}
    updated = proposals.update(ctx.store, row, data, allowed_statuses=("draft", "published"))
    api = proposals.to_api(updated, ctx.base_url, comments_count=len(proposals.comments_for(ctx.store, row["id"])))
    changed = ", ".join(sorted(k for k in data.keys()))
    text = 'Updated proposal #{id} "{title}" ({changed}). Status: {status}. Base total: {total}.\n\n{links}'.format(
        id=api["id"], title=api["title"], changed=changed, status=api["status"],
        total=format_money(api["totals"]["base_total"], api["currency"]), links=_links(api))
    return text, api


TOOL_HANDLERS: Dict[str, Callable[[Dict[str, Any], Context], Tuple[str, Dict[str, Any]]]] = {
    "create_proposal": tool_create_proposal,
    "list_proposals": tool_list_proposals,
    "get_proposal": tool_get_proposal,
    "update_proposal": tool_update_proposal,
}


# ---------------------------------------------------------------------------
# JSON-RPC plumbing
# ---------------------------------------------------------------------------

def _error(msg_id: Any, code: int, message: str, data: Any = None) -> Dict[str, Any]:
    err: Dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": msg_id, "error": err}


def _initialize(params: Dict[str, Any]) -> Dict[str, Any]:
    requested = params.get("protocolVersion")
    version = requested if requested in PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
    return {
        "protocolVersion": version,
        "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": SERVER_INFO,
        "instructions": INSTRUCTIONS,
    }


def _tools_call(params: Dict[str, Any], ctx: Context) -> Dict[str, Any]:
    name = params.get("name")
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        raise RpcError(-32602, "Unknown tool: {!r}. Available: {}".format(name, ", ".join(TOOL_HANDLERS)))
    args = params.get("arguments") or {}
    if not isinstance(args, dict):
        raise RpcError(-32602, "'arguments' must be an object")
    try:
        text, structured = handler(args, ctx)
    except ValidationError as e:
        text = "The request was not saved. Please fix the following and call the tool again:\n- " + "\n- ".join(e.errors)
        return {"content": [{"type": "text", "text": text}], "isError": True}
    except ToolError as e:
        return {"content": [{"type": "text", "text": str(e)}], "isError": True}
    result: Dict[str, Any] = {"content": [{"type": "text", "text": text}], "isError": False}
    if structured is not None:
        result["structuredContent"] = structured
    return result


def handle_message(msg: Any, ctx: Context) -> Optional[Dict[str, Any]]:
    """Process one JSON-RPC message. Returns a response dict, or None for notifications."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return _error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid JSON-RPC 2.0 message")
    method = msg.get("method")
    msg_id = msg.get("id")
    if method is None:
        return None  # a response to a server-initiated request; we never send those
    is_notification = "id" not in msg
    params = msg.get("params") or {}
    try:
        if method == "initialize":
            result = _initialize(params)
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            result = _tools_call(params, ctx)
        elif method.startswith("notifications/"):
            return None
        else:
            raise RpcError(-32601, "Method not found: {}".format(method))
    except RpcError as e:
        return None if is_notification else _error(msg_id, e.code, e.message, e.data)
    except StoreError as e:
        return None if is_notification else _error(msg_id, -32000, "Database error: {}".format(e))
    if is_notification:
        return None
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def handle_payload(payload: Any, ctx: Context) -> Tuple[int, Optional[Any]]:
    """Handle a decoded HTTP body (single message or batch). Returns (http_status, body_or_None)."""
    if isinstance(payload, list):
        if not payload:
            return 400, _error(None, -32600, "Empty batch")
        responses = [r for r in (handle_message(m, ctx) for m in payload) if r is not None]
        return (200, responses) if responses else (202, None)
    response = handle_message(payload, ctx)
    return (200, response) if response is not None else (202, None)
