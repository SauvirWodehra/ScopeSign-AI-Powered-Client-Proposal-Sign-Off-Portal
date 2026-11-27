"""Proposal domain logic: validation, totals, CRUD and the public (client) actions.

Used by both the web API (web.py) and the MCP tools (mcp.py) so behaviour is
identical no matter whether a human or Claude is doing the writing.
"""
from typing import Any, Dict, List, Optional

from .store import Store
from .util import format_money, now_iso, random_suffix, slugify

STATUSES = ("draft", "published", "approved", "declined")
SOURCES = ("claude", "manual")

MAX_ITEMS = 50
MAX_TEXT = 20_000


class ValidationError(Exception):
    def __init__(self, errors: List[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


# ---------------------------------------------------------------------------
# Validation / cleaning
# ---------------------------------------------------------------------------

def _text(value: Any, field: str, errors: List[str], *, required: bool = False,
          max_len: int = 500, default: str = "") -> str:
    if value is None:
        if required:
            errors.append("'{}' is required".format(field))
        return default
    if not isinstance(value, str):
        value = str(value)
    value = value.strip()
    if required and not value:
        errors.append("'{}' must not be empty".format(field))
    if len(value) > max_len:
        errors.append("'{}' is too long (max {} characters)".format(field, max_len))
        value = value[:max_len]
    return value


def _number(value: Any, field: str, errors: List[str], *, default: Optional[float] = None,
            minimum: Optional[float] = None) -> Optional[float]:
    if value is None or value == "":
        if default is None:
            errors.append("'{}' is required".format(field))
        return default
    if isinstance(value, bool):
        errors.append("'{}' must be a number".format(field))
        return default
    try:
        if isinstance(value, str):
            value = value.replace(",", "").replace("$", "").strip()
        number = float(value)
    except (TypeError, ValueError):
        errors.append("'{}' must be a number".format(field))
        return default
    if minimum is not None and number < minimum:
        errors.append("'{}' must be >= {}".format(field, minimum))
        return default
    return number


def _bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "1", "y")
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _list(value: Any, field: str, errors: List[str]) -> List[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        errors.append("'{}' must be a list".format(field))
        return []
    if len(value) > MAX_ITEMS:
        errors.append("'{}' has too many entries (max {})".format(field, MAX_ITEMS))
        return value[:MAX_ITEMS]
    return value


def clean_scope(value: Any, errors: List[str]) -> List[Dict[str, str]]:
    items = []
    for i, raw in enumerate(_list(value, "scope", errors)):
        if isinstance(raw, str):
            raw = {"title": raw}
        if not isinstance(raw, dict):
            errors.append("scope[{}] must be an object with 'title' and 'description'".format(i))
            continue
        items.append({
            "title": _text(raw.get("title"), "scope[{}].title".format(i), errors, required=True, max_len=200),
            "description": _text(raw.get("description"), "scope[{}].description".format(i), errors, max_len=2000),
        })
    return items


def clean_timeline(value: Any, errors: List[str]) -> List[Dict[str, str]]:
    items = []
    for i, raw in enumerate(_list(value, "timeline", errors)):
        if isinstance(raw, str):
            raw = {"milestone": raw}
        if not isinstance(raw, dict):
            errors.append("timeline[{}] must be an object with 'milestone' and 'when'".format(i))
            continue
        items.append({
            "milestone": _text(raw.get("milestone"), "timeline[{}].milestone".format(i), errors, required=True, max_len=200),
            "when": _text(raw.get("when"), "timeline[{}].when".format(i), errors, max_len=100),
        })
    return items


def clean_line_items(value: Any, errors: List[str]) -> List[Dict[str, Any]]:
    items = []
    for i, raw in enumerate(_list(value, "line_items", errors)):
        if not isinstance(raw, dict):
            errors.append("line_items[{}] must be an object with 'name' and 'unit_price'".format(i))
            continue
        items.append({
            "name": _text(raw.get("name"), "line_items[{}].name".format(i), errors, required=True, max_len=200),
            "description": _text(raw.get("description"), "line_items[{}].description".format(i), errors, max_len=1000),
            "quantity": _number(raw.get("quantity"), "line_items[{}].quantity".format(i), errors, default=1.0, minimum=0),
            "unit_price": _number(raw.get("unit_price"), "line_items[{}].unit_price".format(i), errors, minimum=0),
            "optional": _bool(raw.get("optional"), False),
        })
    return items


def validate(data: Dict[str, Any], *, partial: bool, allowed_statuses=STATUSES) -> Dict[str, Any]:
    """Return a cleaned dict of proposal columns. Raises ValidationError.

    With partial=True only the keys present in `data` are validated/returned
    (used for updates). With partial=False the create-time requirements apply.
    """
    if not isinstance(data, dict):
        raise ValidationError(["Expected a JSON object"])
    errors: List[str] = []
    out: Dict[str, Any] = {}

    def want(key: str) -> bool:
        return (not partial) or (key in data)

    if want("title"):
        out["title"] = _text(data.get("title"), "title", errors, required=True, max_len=200)
    if want("client_name"):
        out["client_name"] = _text(data.get("client_name"), "client_name", errors, required=not partial, max_len=200)
    if want("client_email"):
        out["client_email"] = _text(data.get("client_email"), "client_email", errors, max_len=200)
    if want("summary"):
        out["summary"] = _text(data.get("summary"), "summary", errors, required=not partial, max_len=MAX_TEXT)
    if want("scope"):
        out["scope"] = clean_scope(data.get("scope"), errors)
        if not partial and not out["scope"]:
            errors.append("'scope' needs at least one item")
    if want("timeline"):
        out["timeline"] = clean_timeline(data.get("timeline"), errors)
    if want("line_items"):
        out["line_items"] = clean_line_items(data.get("line_items"), errors)
        if not partial and not out["line_items"]:
            errors.append("'line_items' needs at least one item")
    if want("terms"):
        out["terms"] = _text(data.get("terms"), "terms", errors, max_len=MAX_TEXT)
    if want("currency"):
        currency = _text(data.get("currency"), "currency", errors, max_len=3, default="USD").upper() or "USD"
        if len(currency) != 3 or not currency.isalpha():
            errors.append("'currency' must be a 3-letter code such as USD or EUR")
        out["currency"] = currency
    if want("valid_until"):
        valid_until = _text(data.get("valid_until"), "valid_until", errors, max_len=10)
        if valid_until:
            import datetime as dt
            try:
                dt.date.fromisoformat(valid_until)
            except ValueError:
                errors.append("'valid_until' must be a date formatted YYYY-MM-DD")
        out["valid_until"] = valid_until or None
    if "status" in data:
        status = _text(data.get("status"), "status", errors, max_len=20).lower()
        if status not in allowed_statuses:
            errors.append("'status' must be one of: {}".format(", ".join(allowed_statuses)))
        out["status"] = status

    if errors:
        raise ValidationError(errors)
    return out


# ---------------------------------------------------------------------------
# Totals
# ---------------------------------------------------------------------------

def line_total(item: Dict[str, Any]) -> float:
    return round(float(item.get("quantity") or 0) * float(item.get("unit_price") or 0), 2)


def totals(line_items: List[Dict[str, Any]], selected_optional: Optional[List[int]] = None) -> Dict[str, float]:
    base = sum(line_total(i) for i in line_items if not i.get("optional"))
    optional = sum(line_total(i) for i in line_items if i.get("optional"))
    chosen = 0.0
    if selected_optional is not None:
        for idx in selected_optional:
            if 0 <= idx < len(line_items) and line_items[idx].get("optional"):
                chosen += line_total(line_items[idx])
    return {
        "base_total": round(base, 2),
        "optional_total": round(optional, 2),
        "selected_total": round(base + chosen, 2),
    }


# ---------------------------------------------------------------------------
# Serialisation
# ---------------------------------------------------------------------------

def public_url(base_url: str, slug: str) -> str:
    return "{}/p/{}".format(base_url, slug)


def edit_url(base_url: str, proposal_id: int) -> str:
    return "{}/edit/{}".format(base_url, proposal_id)


def to_api(row: Dict[str, Any], base_url: str, *, comments: Optional[List[dict]] = None,
           comments_count: Optional[int] = None, decision: Optional[dict] = None) -> Dict[str, Any]:
    items = row.get("line_items") or []
    selected = decision.get("selected_items") if decision else None
    data = {
        "id": row["id"],
        "slug": row["slug"],
        "title": row["title"],
        "client_name": row.get("client_name", ""),
        "client_email": row.get("client_email", ""),
        "summary": row.get("summary", ""),
        "scope": row.get("scope") or [],
        "timeline": row.get("timeline") or [],
        "line_items": [dict(i, line_total=line_total(i)) for i in items],
        "terms": row.get("terms", ""),
        "currency": row.get("currency", "USD"),
        "valid_until": row.get("valid_until"),
        "status": row.get("status", "draft"),
        "source": row.get("source", "manual"),
        "view_count": row.get("view_count", 0),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
        "published_at": row.get("published_at"),
        "edit_url": edit_url(base_url, row["id"]),
        "public_url": public_url(base_url, row["slug"]),
        "totals": totals(items, selected),
        "decision": decision_to_api(decision) if decision else None,
    }
    if comments is not None:
        data["comments"] = [comment_to_api(c) for c in comments]
        data["comments_count"] = len(comments)
    elif comments_count is not None:
        data["comments_count"] = comments_count
    return data


def comment_to_api(c: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": c["id"], "author_name": c["author_name"], "body": c["body"], "created_at": c["created_at"]}


def decision_to_api(d: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": d["id"],
        "decision": d["decision"],
        "signer_name": d["signer_name"],
        "signer_email": d.get("signer_email", ""),
        "note": d.get("note", ""),
        "selected_items": d.get("selected_items") or [],
        "total": float(d.get("total") or 0),
        "created_at": d["created_at"],
    }


# ---------------------------------------------------------------------------
# CRUD (owner side)
# ---------------------------------------------------------------------------

def _unique_slug(store: Store, title: str) -> str:
    base = slugify(title)
    for _ in range(20):
        slug = "{}-{}".format(base, random_suffix())
        if not store.select_one("proposals", {"slug": slug}):
            return slug
    return "{}-{}".format(base, random_suffix(10))


def create(store: Store, workspace_id: int, data: Dict[str, Any], *, source: str = "manual",
           publish: bool = False) -> Dict[str, Any]:
    cleaned = validate(data, partial=False, allowed_statuses=("draft", "published"))
    status = cleaned.pop("status", "published" if publish else "draft")
    now = now_iso()
    row = {
        "workspace_id": workspace_id,
        "slug": _unique_slug(store, cleaned["title"]),
        "title": cleaned["title"],
        "client_name": cleaned.get("client_name", ""),
        "client_email": cleaned.get("client_email", ""),
        "summary": cleaned.get("summary", ""),
        "scope": cleaned.get("scope", []),
        "timeline": cleaned.get("timeline", []),
        "line_items": cleaned.get("line_items", []),
        "terms": cleaned.get("terms", ""),
        "currency": cleaned.get("currency", "USD"),
        "valid_until": cleaned.get("valid_until"),
        "status": status,
        "source": source if source in SOURCES else "manual",
        "view_count": 0,
        "created_at": now,
        "updated_at": now,
        "published_at": now if status == "published" else None,
    }
    return store.insert("proposals", row)


def create_blank(store: Store, workspace_id: int) -> Dict[str, Any]:
    """Empty draft for the dashboard's "New proposal" button."""
    return create(store, workspace_id, {
        "title": "Untitled proposal",
        "client_name": "Client name",
        "summary": "Describe what you will deliver and why it matters to the client.",
        "scope": [{"title": "First deliverable", "description": ""}],
        "line_items": [{"name": "Project fee", "quantity": 1, "unit_price": 0, "optional": False}],
        "timeline": [],
        "terms": "",
        "currency": "USD",
    })


def get(store: Store, workspace_id: int, proposal_id: int) -> Optional[Dict[str, Any]]:
    return store.select_one("proposals", {"id": proposal_id, "workspace_id": workspace_id})


def get_by_slug_for_workspace(store: Store, workspace_id: int, slug: str) -> Optional[Dict[str, Any]]:
    return store.select_one("proposals", {"slug": slug, "workspace_id": workspace_id})


def list_for_workspace(store: Store, workspace_id: int, status: Optional[str] = None,
                       limit: Optional[int] = None) -> List[Dict[str, Any]]:
    filters: Dict[str, Any] = {"workspace_id": workspace_id}
    if status:
        filters["status"] = status
    return store.select("proposals", filters, order=[("updated_at", "desc")], limit=limit)


def activity_for(store: Store, proposal_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """Comment counts and the latest decision for many proposals at once."""
    result: Dict[int, Dict[str, Any]] = {pid: {"comments_count": 0, "decision": None} for pid in proposal_ids}
    if not proposal_ids:
        return result
    for c in store.select("comments", {"proposal_id": ("in", proposal_ids)}):
        result[c["proposal_id"]]["comments_count"] += 1
    for d in store.select("decisions", {"proposal_id": ("in", proposal_ids)}, order=[("created_at", "desc")]):
        slot = result[d["proposal_id"]]
        if slot["decision"] is None:
            slot["decision"] = d
    return result


def comments_for(store: Store, proposal_id: int) -> List[Dict[str, Any]]:
    return store.select("comments", {"proposal_id": proposal_id}, order=[("created_at", "asc")])


def latest_decision(store: Store, proposal_id: int) -> Optional[Dict[str, Any]]:
    return store.select_one("decisions", {"proposal_id": proposal_id}, order=[("created_at", "desc")])


def update(store: Store, row: Dict[str, Any], data: Dict[str, Any], *,
           allowed_statuses=STATUSES) -> Dict[str, Any]:
    cleaned = validate(data, partial=True, allowed_statuses=allowed_statuses)
    if not cleaned:
        raise ValidationError(["Nothing to update - pass at least one field"])
    cleaned["updated_at"] = now_iso()
    new_status = cleaned.get("status")
    if new_status == "published" and row.get("status") != "published":
        cleaned["published_at"] = cleaned["updated_at"]
    rows = store.update("proposals", {"id": row["id"]}, cleaned)
    return rows[0] if rows else {**row, **cleaned}


def delete(store: Store, row: Dict[str, Any]) -> None:
    # Child rows first: SQLite only cascades with foreign_keys=ON, so be explicit.
    store.delete("comments", {"proposal_id": row["id"]})
    store.delete("decisions", {"proposal_id": row["id"]})
    store.delete("proposals", {"id": row["id"]})


# ---------------------------------------------------------------------------
# Public (client side)
# ---------------------------------------------------------------------------

def get_public(store: Store, slug: str) -> Optional[Dict[str, Any]]:
    row = store.select_one("proposals", {"slug": slug})
    if not row or row.get("status") == "draft":
        return None
    return row


def record_view(store: Store, row: Dict[str, Any]) -> None:
    store.update("proposals", {"id": row["id"]}, {"view_count": int(row.get("view_count") or 0) + 1})


def add_comment(store: Store, row: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
    errors: List[str] = []
    author = _text(data.get("author_name"), "author_name", errors, required=True, max_len=120)
    body = _text(data.get("body"), "body", errors, required=True, max_len=5000)
    if errors:
        raise ValidationError(errors)
    return store.insert("comments", {
        "proposal_id": row["id"], "author_name": author, "body": body, "created_at": now_iso(),
    })


def record_decision(store: Store, row: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
    """Client approves (signs) or declines (requests changes)."""
    if row.get("status") in ("approved", "declined"):
        raise ValidationError(["This proposal already has a decision recorded"])
    errors: List[str] = []
    decision = _text(data.get("decision"), "decision", errors, required=True, max_len=20).lower()
    if decision not in ("approved", "declined"):
        errors.append("'decision' must be 'approved' or 'declined'")
    signer = _text(data.get("signer_name"), "signer_name", errors, required=True, max_len=120)
    email = _text(data.get("signer_email"), "signer_email", errors, max_len=200)
    note = _text(data.get("note"), "note", errors, required=(decision == "declined"), max_len=5000)
    raw_selected = data.get("selected_items") or []
    if not isinstance(raw_selected, list):
        errors.append("'selected_items' must be a list of line-item indexes")
        raw_selected = []
    selected: List[int] = []
    items = row.get("line_items") or []
    for v in raw_selected:
        try:
            idx = int(v)
        except (TypeError, ValueError):
            continue
        if 0 <= idx < len(items) and items[idx].get("optional") and idx not in selected:
            selected.append(idx)
    if decision == "approved" and not _bool(data.get("agreed"), False):
        errors.append("You must tick the box to confirm you agree to the terms")
    if errors:
        raise ValidationError(errors)

    total = totals(items, selected)["selected_total"] if decision == "approved" else 0.0
    record = store.insert("decisions", {
        "proposal_id": row["id"],
        "decision": decision,
        "signer_name": signer,
        "signer_email": email,
        "note": note,
        "selected_items": sorted(selected),
        "total": total,
        "created_at": now_iso(),
    })
    store.update("proposals", {"id": row["id"]}, {"status": decision, "updated_at": now_iso()})
    return record


def describe_money(row: Dict[str, Any]) -> str:
    t = totals(row.get("line_items") or [])
    text = format_money(t["base_total"], row.get("currency", "USD"))
    if t["optional_total"]:
        text += " (+ {} in optional items)".format(format_money(t["optional_total"], row.get("currency", "USD")))
    return text
