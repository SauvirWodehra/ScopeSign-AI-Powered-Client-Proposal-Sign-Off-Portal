#!/usr/bin/env python3
"""Simulate what Claude does over MCP, then what the client does on the public page.

Runs the whole lifecycle against a running server (python3 server.py):

  1. "Claude" connects to the MCP endpoint (initialize, tools/list)
  2. "Claude" calls create_proposal with structured content   -> lands in the dashboard
  3. "Claude" publishes it with update_proposal               -> public link goes live
  4. The "client" opens the public link, comments, ticks an add-on and signs
  5. "Claude" reads the activity back with get_proposal

Usage:  python3 scripts/demo_claude.py [--base http://127.0.0.1:8000] [--token ss_...]
Without --token it logs in with the demo account and reads the token from the API.
"""
import argparse
import http.cookiejar
import json
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000"
jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def http(method, path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json", "Accept": "application/json", **(headers or {})})
    try:
        with opener.open(req, timeout=30) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw.decode("utf-8", "replace")


class Mcp:
    def __init__(self, token):
        self.token = token
        self.n = 0

    def call(self, method, params=None):
        self.n += 1
        status, body = http("POST", "/mcp", {"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}},
                            {"Authorization": "Bearer " + self.token})
        if status != 200 or "error" in (body or {}):
            raise SystemExit("MCP {} failed: HTTP {} {}".format(method, status, body))
        return body["result"]

    def notify(self, method):
        status, _ = http("POST", "/mcp", {"jsonrpc": "2.0", "method": method}, {"Authorization": "Bearer " + self.token})
        assert status == 202, "notification should be 202, got {}".format(status)

    def tool(self, name, arguments):
        result = self.call("tools/call", {"name": name, "arguments": arguments})
        if result.get("isError"):
            raise SystemExit("Tool {} returned an error:\n{}".format(name, result["content"][0]["text"]))
        return result


def step(title):
    print("\n" + "=" * 72 + "\n" + title + "\n" + "=" * 72)


def main():
    global BASE
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--token", default="")
    args = ap.parse_args()
    BASE = args.base.rstrip("/")

    try:
        status, health = http("GET", "/health")
    except urllib.error.URLError as e:
        raise SystemExit(
            "\nCannot connect to {} ({}).\n"
            "The ScopeSign server is not running. Open a SECOND terminal and start it first:\n\n"
            "    cd ~/Desktop/sauvir\n"
            "    python3 server.py\n\n"
            "then run this script again here. (Using another port? pass --base http://127.0.0.1:<port>)".format(BASE, e.reason))
    if status != 200:
        raise SystemExit("Server at {} answered HTTP {} on /health - is this the ScopeSign server?".format(BASE, status))
    print("Server OK - database: {}".format(health["database"]))

    token = args.token
    if not token:
        status, _ = http("POST", "/api/login", {"email": "demo@example.com", "password": "demo1234"})
        assert status == 200, "demo login failed"
        token = http("GET", "/api/connect-info")[1]["token"]
        jar.clear()  # the "client" below must be anonymous (so views count)
    mcp = Mcp(token)

    step("1. Claude connects to the MCP server")
    init = mcp.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "demo", "version": "1"}})
    mcp.notify("notifications/initialized")
    tools = mcp.call("tools/list")["tools"]
    print("protocol {}  server {}  tools: {}".format(init["protocolVersion"], init["serverInfo"]["name"], ", ".join(t["name"] for t in tools)))

    step("2. Claude turns call notes into a proposal -> create_proposal")
    created = mcp.tool("create_proposal", {
        "title": "Customer portal for Acme Logistics",
        "client_name": "Acme Logistics",
        "client_email": "ops@acmelogistics.example",
        "summary": ("Acme's customers currently email for shipment status and invoices. We will build a secure "
                    "customer portal with live tracking, invoice download and an admin panel, launching in 10 weeks."),
        "scope": [
            {"title": "Discovery & UX", "description": "Stakeholder interviews, user flows, clickable prototype."},
            {"title": "Portal build", "description": "Login, shipment tracking, invoice download, notifications."},
            {"title": "Admin panel", "description": "Customer management, shipment status updates, invoice upload."},
            {"title": "Launch & handover", "description": "Deployment, documentation, 2 training sessions."},
        ],
        "timeline": [{"milestone": "Prototype approved", "when": "Week 2"}, {"milestone": "Beta with 5 customers", "when": "Week 7"},
                     {"milestone": "Launch", "when": "Week 10"}],
        "line_items": [
            {"name": "Discovery & UX", "quantity": 1, "unit_price": 6000},
            {"name": "Portal build", "quantity": 1, "unit_price": 24000},
            {"name": "Admin panel", "quantity": 1, "unit_price": 9000},
            {"name": "Mobile app wrapper (iOS/Android)", "description": "Store-ready wrapper of the portal", "quantity": 1, "unit_price": 7500, "optional": True},
            {"name": "Priority support", "description": "Per month, first 3 months", "quantity": 3, "unit_price": 900, "optional": True},
        ],
        "terms": "50% on signature, 25% at beta, 25% at launch. Two revision rounds per deliverable. Valid 30 days.",
        "currency": "USD",
        "valid_until": "2026-12-31",
    })
    print(created["content"][0]["text"])
    proposal = created["structuredContent"]
    pid, slug = proposal["id"], proposal["slug"]

    step("3a. Public link before publishing (draft) -> should be unavailable")
    status, body = http("GET", "/api/public/" + slug)
    print("HTTP {} - {}".format(status, body.get("error") if isinstance(body, dict) else body))
    assert status == 404

    step("3b. Owner (or Claude) publishes -> update_proposal(status=published)")
    print(mcp.tool("update_proposal", {"id": pid, "status": "published"})["content"][0]["text"])

    step("4. Client opens the public link, comments, picks an add-on and signs")
    status, pub = http("GET", "/api/public/" + slug)
    assert status == 200, pub
    print("Client sees '{}' prepared by {} - {} line items, base {} {}".format(
        pub["title"], pub["prepared_by"], len(pub["line_items"]), pub["totals"]["base_total"], pub["currency"]))
    status, c = http("POST", "/api/public/{}/comments".format(slug), {"author_name": "Priya (Acme)", "body": "Can the beta start with 10 customers instead of 5?"})
    assert status == 201, c
    print("Comment posted:", c["comment"]["body"])
    optional_idx = [i for i, it in enumerate(pub["line_items"]) if it["optional"]][0]
    status, signed = http("POST", "/api/public/{}/decision".format(slug), {
        "decision": "approved", "signer_name": "Priya Raman", "signer_email": "priya@acmelogistics.example",
        "agreed": True, "selected_items": [optional_idx]})
    assert status == 200, signed
    d = signed["decision"]
    print("Signed by {} - add-on '{}' selected - agreed total {} {}".format(
        d["signer_name"], pub["line_items"][optional_idx]["name"], d["total"], signed["currency"]))

    step("5. Claude reads the outcome back -> get_proposal")
    got = mcp.tool("get_proposal", {"id": pid})["structuredContent"]
    print("status={} views={} comments={} decision={} by {}".format(
        got["status"], got["view_count"], len(got["comments"]), got["decision"]["decision"], got["decision"]["signer_name"]))
    assert got["status"] == "approved" and len(got["comments"]) == 1 and got["view_count"] >= 1

    step("Done - open these in your browser")
    print("Dashboard : {}/   (demo@example.com / demo1234)".format(BASE))
    print("Edit      : {}".format(got["edit_url"]))
    print("Public    : {}".format(got["public_url"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
