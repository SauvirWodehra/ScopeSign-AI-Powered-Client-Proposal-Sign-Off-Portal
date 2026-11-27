#!/usr/bin/env python3
"""Start ScopeSign: web dashboard + public proposal pages + MCP endpoint, one process.

    python3 server.py              # http://127.0.0.1:8000
    python3 server.py --port 9000
    SCOPESIGN_HOST=0.0.0.0 python3 server.py   # when hosting

Standard library only. Database: Supabase when .env is filled in, else a local SQLite file.
"""
import argparse
import sys

from app import config, seed
from app.store import StoreError, get_store
from app.web import AppHandler, AppServer


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the ScopeSign server")
    parser.add_argument("--host", default=config.HOST)
    parser.add_argument("--port", type=int, default=config.PORT)
    args = parser.parse_args()

    store = get_store()
    try:
        store.ping()
        workspace = seed.seed(store)
    except StoreError as e:
        print("\nDatabase problem:\n  {}\n".format(e), file=sys.stderr)
        return 1

    base = config.BASE_URL or "http://{}:{}".format("127.0.0.1" if args.host in ("0.0.0.0", "") else args.host, args.port)
    print("""
{name} v{version}
  Database : {db}
  Web app  : {base}
  Login    : {email}  /  {password}
  MCP URL  : {base}/mcp          (header  Authorization: Bearer <token>)
  Token    : {token}
  Health   : {base}/health

  Connect Claude Desktop locally (no deployment needed): open the dashboard ->
  "Connect to Claude" -> copy the config snippet into claude_desktop_config.json.
  Simulate Claude without Claude:  python3 scripts/demo_claude.py

Press Ctrl+C to stop.""".format(
        name=config.APP_NAME, version=config.APP_VERSION, db=store.describe(), base=base,
        email=config.DEMO_EMAIL, password=config.DEMO_PASSWORD, token=workspace["api_token"]))

    httpd = AppServer((args.host, args.port), AppHandler, store)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
