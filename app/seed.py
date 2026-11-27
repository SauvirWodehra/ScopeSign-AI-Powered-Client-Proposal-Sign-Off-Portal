"""Creates the demo account and two polished example proposals on first start."""
import datetime as dt

from . import auth, config, proposals
from .store import Store


def _days_ago(days: int, hours: int = 0) -> str:
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days, hours=hours)).isoformat()


def _in_days(days: int) -> str:
    return (dt.date.today() + dt.timedelta(days=days)).isoformat()


def seed(store: Store) -> dict:
    workspace = auth.get_workspace_by_email(store, config.DEMO_EMAIL)
    if not workspace:
        workspace = auth.create_workspace(store, config.DEMO_WORKSPACE_NAME, config.DEMO_EMAIL, config.DEMO_PASSWORD)

    if proposals.list_for_workspace(store, workspace["id"], limit=1):
        return workspace  # already seeded

    # 1) Published proposal with client activity ---------------------------
    p1 = proposals.create(store, workspace["id"], {
        "title": "Brand refresh & website redesign for Northwind Coffee",
        "client_name": "Northwind Coffee Roasters",
        "client_email": "sam@northwindcoffee.example",
        "summary": (
            "Northwind is opening two new locations this spring and the current site no longer reflects "
            "the brand or sells beans online effectively. We will refresh the visual identity, redesign the "
            "website around wholesale and subscription customers, and hand over a system your team can "
            "update without a developer."
        ),
        "scope": [
            {"title": "Discovery & brand audit", "description": "Two stakeholder workshops, competitor review and a one-page creative direction."},
            {"title": "Visual identity refresh", "description": "Updated logo lock-ups, colour system, typography and packaging label templates."},
            {"title": "Website redesign (8 pages)", "description": "Home, Shop, Subscriptions, Wholesale, Locations, About, Journal, Contact - responsive, accessible, fast."},
            {"title": "Content migration & launch", "description": "Move existing products and posts, set up redirects, launch checklist and 30 days of post-launch support."},
        ],
        "timeline": [
            {"milestone": "Kick-off & discovery", "when": "Week 1"},
            {"milestone": "Identity concepts presented", "when": "Week 3"},
            {"milestone": "Website design approved", "when": "Week 6"},
            {"milestone": "Build, migration, QA", "when": "Weeks 7-9"},
            {"milestone": "Launch", "when": "Week 10"},
        ],
        "line_items": [
            {"name": "Discovery & brand audit", "description": "Workshops, audit, creative direction", "quantity": 1, "unit_price": 2400, "optional": False},
            {"name": "Visual identity refresh", "description": "Logo, colour, type, label templates", "quantity": 1, "unit_price": 5200, "optional": False},
            {"name": "Website design & build", "description": "8 pages, CMS, training session", "quantity": 1, "unit_price": 9800, "optional": False},
            {"name": "Product photography day", "description": "On-site shoot, 40 edited images", "quantity": 1, "unit_price": 1800, "optional": True},
            {"name": "Monthly care plan", "description": "Updates, backups, 2h of changes per month (first 6 months)", "quantity": 6, "unit_price": 350, "optional": True},
        ],
        "terms": (
            "50% deposit to book the start date, 50% on launch. Two rounds of revisions are included per "
            "deliverable. Stock photography and third-party fees (hosting, fonts) are billed at cost. "
            "This quote is valid for 30 days."
        ),
        "currency": "USD",
        "valid_until": _in_days(30),
    }, source="claude")
    store.update("proposals", {"id": p1["id"]}, {
        "status": "published", "view_count": 14,
        "created_at": _days_ago(5), "updated_at": _days_ago(1, 3), "published_at": _days_ago(4),
    })
    store.insert("comments", {"proposal_id": p1["id"], "author_name": "Sam Ortega (Northwind)",
                              "body": "Love the direction. Can the photography day cover both new locations, or is that a second day?",
                              "created_at": _days_ago(2, 5)})
    store.insert("comments", {"proposal_id": p1["id"], "author_name": "Sam Ortega (Northwind)",
                              "body": "Also - is the care plan month-to-month after the first six months?",
                              "created_at": _days_ago(2, 4)})

    # 2) Approved (signed) proposal -----------------------------------------
    p2 = proposals.create(store, workspace["id"], {
        "title": "Quarterly SEO & content retainer for Harbor Dental",
        "client_name": "Harbor Dental Group",
        "client_email": "maya@harbordental.example",
        "summary": (
            "Harbor Dental wants to rank for implant and Invisalign searches across the three clinics. "
            "This retainer covers technical SEO fixes, two long-form articles per month, local listing "
            "management and a monthly report call."
        ),
        "scope": [
            {"title": "Technical SEO baseline", "description": "Crawl, Core Web Vitals fixes, schema for all three locations."},
            {"title": "Content programme", "description": "Two 1,200-word articles per month, briefed and edited for E-E-A-T."},
            {"title": "Local SEO", "description": "Google Business Profile optimisation, citation clean-up, review response templates."},
            {"title": "Reporting", "description": "Looker Studio dashboard and a 30-minute monthly review call."},
        ],
        "timeline": [
            {"milestone": "Technical fixes live", "when": "Month 1"},
            {"milestone": "First 4 articles published", "when": "Month 2"},
            {"milestone": "Quarterly review", "when": "Month 3"},
        ],
        "line_items": [
            {"name": "SEO & content retainer", "description": "Per month, 3-month minimum", "quantity": 3, "unit_price": 2200, "optional": False},
            {"name": "Technical SEO baseline (one-off)", "description": "Audit and fixes in month 1", "quantity": 1, "unit_price": 1500, "optional": False},
            {"name": "Patient video testimonials", "description": "Half-day shoot, 3 edited clips", "quantity": 1, "unit_price": 1900, "optional": True},
        ],
        "terms": "Invoiced monthly in advance, net 15. Either side may cancel after the first quarter with 30 days' notice.",
        "currency": "USD",
        "valid_until": _in_days(14),
    }, source="manual")
    approved_items = [2]
    total = proposals.totals(p2["line_items"], approved_items)["selected_total"]
    store.update("proposals", {"id": p2["id"]}, {
        "status": "approved", "view_count": 9,
        "created_at": _days_ago(12), "updated_at": _days_ago(6), "published_at": _days_ago(11),
    })
    store.insert("comments", {"proposal_id": p2["id"], "author_name": "Dr. Maya Chen",
                              "body": "Approved from our side - looking forward to the kick-off next week.",
                              "created_at": _days_ago(6, 1)})
    store.insert("decisions", {"proposal_id": p2["id"], "decision": "approved", "signer_name": "Dr. Maya Chen",
                               "signer_email": "maya@harbordental.example", "note": "",
                               "selected_items": approved_items, "total": total, "created_at": _days_ago(6)})
    return workspace
