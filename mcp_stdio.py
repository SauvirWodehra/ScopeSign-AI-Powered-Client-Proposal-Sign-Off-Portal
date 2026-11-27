#!/usr/bin/env python3
"""stdio -> HTTP bridge so Claude Desktop can use the ScopeSign MCP server locally.

Claude Desktop launches this script and speaks MCP over stdin/stdout. Every
JSON-RPC message is forwarded verbatim to the real Streamable HTTP endpoint
(/mcp) and the HTTP response is written back to stdout. No third-party packages.

    python3 mcp_stdio.py --url http://127.0.0.1:8000/mcp --token ss_xxx

The dashboard's "Connect to Claude" panel generates the exact
claude_desktop_config.json snippet with these values filled in.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request


def log(message: str) -> None:
    sys.stderr.write("[scopesign-bridge] {}\n".format(message))
    sys.stderr.flush()


def write(obj) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def forward(url: str, token: str, raw_line: str):
    req = urllib.request.Request(
        url, data=raw_line.encode("utf-8"), method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": "Bearer " + token,
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = resp.read().decode("utf-8")
        ctype = resp.headers.get("Content-Type", "")
    if not body.strip():
        return []  # 202 Accepted for notifications
    if "text/event-stream" in ctype:
        messages = []
        for line in body.splitlines():
            if line.startswith("data:"):
                data = line[5:].strip()
                if data:
                    messages.append(json.loads(data))
        return messages
    parsed = json.loads(body)
    return parsed if isinstance(parsed, list) else [parsed]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=os.environ.get("SCOPESIGN_MCP_URL", "http://127.0.0.1:8000/mcp"))
    parser.add_argument("--token", default=os.environ.get("SCOPESIGN_TOKEN", ""))
    args = parser.parse_args()
    if not args.token:
        log("missing --token (or SCOPESIGN_TOKEN); copy it from the dashboard's Connect panel")
    log("forwarding stdio to {}".format(args.url))

    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            message = json.loads(raw)
        except ValueError:
            write({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        msg_id = message.get("id") if isinstance(message, dict) else None
        try:
            for response in forward(args.url, args.token, raw):
                write(response)
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")
            log("HTTP {} from server: {}".format(e.code, detail[:300]))
            if msg_id is not None:
                try:
                    write(json.loads(detail))  # server already answered in JSON-RPC form
                except ValueError:
                    write({"jsonrpc": "2.0", "id": msg_id,
                           "error": {"code": -32000, "message": "HTTP {} from ScopeSign: {}".format(e.code, detail[:200])}})
        except urllib.error.URLError as e:
            log("cannot reach {}: {} - is `python3 server.py` running?".format(args.url, e.reason))
            if msg_id is not None:
                write({"jsonrpc": "2.0", "id": msg_id,
                       "error": {"code": -32000, "message": "ScopeSign server unreachable at {} ({})".format(args.url, e.reason)}})
    return 0


if __name__ == "__main__":
    sys.exit(main())
