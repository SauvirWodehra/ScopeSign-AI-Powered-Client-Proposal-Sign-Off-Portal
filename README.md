# ScopeSign — AI-Powered Client Proposal & Sign-Off Portal

> **Claude drafts it. You price it. Your client signs it.**

ScopeSign is a lightweight SaaS-style web app that lets freelancers and agencies turn call notes into polished client proposals — in seconds — by connecting Claude AI through the **Model Context Protocol (MCP)**. No AI code lives in this app: Claude thinks on the user's side and sends structured data here; ScopeSign stores, presents, and collects signatures.

---

## ✨ Features

- 🤖 **Claude-powered drafting** — describe a client call; Claude builds a complete structured proposal (scope, timeline, pricing, payment terms) and creates it via MCP
- ✍️ **Editable dashboard** — every field Claude generated is fully editable before publishing
- 🔗 **Live public proposal page** — shareable link where clients can toggle optional add-ons, see a live price total, leave comments, and approve or decline
- 📬 **Client sign-off flow** — clients enter their name and sign digitally; the approval lands instantly in your dashboard
- 📊 **Real-time stats** — view counts, comment counts, approval status, all auto-refreshing
- 🗄️ **Supabase (Postgres) or SQLite** — runs on SQLite locally with zero config; switch to Supabase for hosting by pasting two values in `.env`
- 📦 **Zero dependencies** — Python standard library + plain HTML/CSS/JS. Nothing to `pip install`

---

## 🔄 How it works

```
[1] You tell Claude:   "Just got off a call with Acme — build a proposal, two optional add-ons"
[2] Claude thinks      → drafts structured JSON → calls MCP tool  create_proposal
[3] Lands in your app  → review draft in dashboard → tweak prices → Publish
[4] Share the link     → client toggles add-ons, comments, clicks Approve & sign
                        → signature appears in your dashboard instantly
```

---

## 🚀 Quick Start (Local)

**No installation required** — Python standard library only.

```bash
cd sauvir
python server.py
```

Open **http://127.0.0.1:8000** and log in with:

| Field    | Value              |
|----------|--------------------|
| Email    | `demo@example.com` |
| Password | `demo1234`         |

Two example proposals are pre-seeded on first run (one published with comments, one approved).

---

## 🗺️ Pages

| Page | URL | Audience |
|---|---|---|
| Login | `/login` | You |
| Dashboard | `/` | You — proposal list, stats, Connect to Claude |
| Editor | `/edit/<id>` | You — edit every field, publish, delete, view client activity |
| Public proposal | `/p/<slug>` | Your client — no login, add-on toggles, comments, sign-off |
| Health check | `/health` | Ops — JSON with DB status |

---

## ⚡ Connect Claude

### Option A — Claude Desktop (local, no deployment needed)

1. Start `server.py`
2. Open the dashboard → click **Connect to Claude**
3. Copy the config snippet shown → paste into `claude_desktop_config.json` (Claude Desktop → Settings → Developer → Edit Config)
4. Restart Claude Desktop — ScopeSign appears as a connected tool

### Option B — Claude.ai / Custom Connector (needs public URL)

Deploy the app (see below) or expose it with `ngrok http 8000`, then:

Claude → Settings → Connectors → *Add custom connector* → paste:
```
https://your-app.onrender.com/mcp/<token>
```

### Try it
> *"I just finished a call with Acme Logistics. They need a customer portal with order tracking and invoices — roughly $40k, 10 weeks. Create a proposal in ScopeSign with two optional add-ons and give me the links."*

Claude calls `create_proposal` and returns your **Edit** and **Public** links.

---

## 🛠️ MCP Tools

| Tool | What it does |
|---|---|
| `create_proposal` | Validated structured fields → draft record → returns edit URL + public URL |
| `list_proposals` | All proposals with status, totals, view counts, comment counts, links |
| `get_proposal` | Full record + client activity (comments, approval/decline) |
| `update_proposal` | Partial edits; set `status: published\|draft` to publish/unpublish |

**Auth:** `Authorization: Bearer <token>` header, or token in path `/mcp/<token>`.

---

## 🗄️ Database Setup (Supabase)

The app uses **SQLite locally** (zero config). For hosting, switch to **Supabase**:

1. Go to [supabase.com](https://supabase.com) → **New project** (free tier)
2. **SQL Editor** → paste contents of `supabase/setup.sql` → **Run** (creates 5 tables)
3. **Project Settings** → **API Keys** → copy **Project URL** and **service_role** key
4. Paste both in `.env`:
   ```env
   SUPABASE_URL=https://xxxx.supabase.co
   SUPABASE_KEY=eyJ...
   ```
5. Run `python server.py` — banner shows `Database : Supabase (...)`

---

## ☁️ Deploy to Render

1. Push this repo to GitHub (`.env` is git-ignored — your keys stay private)
2. [render.com](https://render.com) → **New +** → **Web Service** → connect repo
3. Render auto-detects `render.yaml`. Add environment variables in the dashboard:

   | Key | Value |
   |---|---|
   | `SUPABASE_URL` | `https://xxxx.supabase.co` |
   | `SUPABASE_KEY` | your `service_role` key |
   | `SCOPESIGN_HOST` | `0.0.0.0` |
   | `SCOPESIGN_BASE_URL` | `https://your-app.onrender.com` |

4. **Start command:** `python server.py`
5. MCP URL for Claude: `https://your-app.onrender.com/mcp/<token>`

---

## 📁 Project Layout

```
server.py              Entry point (stdlib http.server, threaded)
mcp_stdio.py           stdio → HTTP bridge for Claude Desktop (local use)
render.yaml            Render deployment config
.env                   Supabase URL + key (only file you edit, git-ignored)
supabase/
  setup.sql            One-time schema: 5 tables (workspaces, sessions, proposals, comments, decisions)
app/
  config.py            Env + .env loading, all runtime settings
  store.py             SupabaseStore (REST) and SqliteStore behind one interface
  auth.py              PBKDF2 passwords, session cookies, workspace API tokens
  proposals.py         Validation, totals, CRUD, public comment/approval logic
  mcp.py               JSON-RPC 2.0: initialize / ping / tools/list / tools/call
  web.py               Routes: pages, /api/*, /api/public/*, /mcp
  seed.py              Demo account + two example proposals
web/
  login.html           Login page
  dashboard.html       Proposal list + stats + Claude connector
  editor.html          Proposal editor with client activity sidebar
  public.html          Client-facing proposal page
  assets/              style.css, common.js, dashboard.js, editor.js, public.js
scripts/
  demo_claude.py       End-to-end MCP simulation (create → publish → sign → read back)
```

---

## 🧪 Simulate Claude Without Claude

```bash
python scripts/demo_claude.py
```

Walks the full lifecycle — MCP connect → create proposal → publish → client comments and signs → read back — and prints the edit and public links.

---

## 🔒 Security Notes

- The `service_role` / `sb_secret_...` key **never reaches the browser** — only the Python server holds it
- Row Level Security is enabled on all Supabase tables; the `anon` key is intentionally blocked
- Session cookies are `HttpOnly` with PBKDF2-hashed passwords
- `.env` is in `.gitignore` — never committed

---

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python 3 — standard library only (`http.server`, `urllib`, `sqlite3`) |
| Frontend | Vanilla HTML / CSS / JavaScript — no frameworks |
| Database | Supabase (Postgres via REST API) · SQLite (local fallback) |
| AI integration | Model Context Protocol (MCP) — Streamable HTTP, JSON-RPC 2.0 |
| Hosting | Render (or any Python host — Railway, Fly.io, etc.) |

---

## License

MIT
