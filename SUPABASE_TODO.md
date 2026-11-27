t# TODO — switch the database from local SQLite to Supabase

**Current state:** the app runs on Python's built-in SQLite (`data/scopesign.db`). That is
fine for local testing but the file is lost on most hosting platforms, so for hosting the
app should use Supabase (hosted Postgres).

**The code for Supabase is already written** (`app/store.py` → `SupabaseStore`, talks to
Supabase's REST API with `urllib`, no packages). What is missing is only the Supabase
project and its two values. Everything you need to paste goes in **one file: `.env`**
(project root, next to `server.py`).

> Not yet verified against a real Supabase project (no keys were available). The first run
> may surface a small bug; the server prints a specific error message if so — send me that line.

---

## Step 1 — Create a Supabase project (≈3 min)

1. Go to https://supabase.com → **Start your project** → sign in (GitHub or email).
2. **New project**:
   - Organization: any (a personal one is created for you)
   - Name: `scopesign`
   - Database password: choose one and save it somewhere — the app does **not** need it,
     Supabase needs it only for direct Postgres access
   - Region: the one closest to you
   - Plan: **Free**
3. Wait ~1–2 minutes until the project status is "Active".

## Step 2 — Create the tables (≈1 min)

1. In the left sidebar click **SQL Editor** → **New query**.
2. Open the file `supabase/setup.sql` from this folder, copy **all** of it, paste it in the
   editor, click **Run** (or Cmd+Enter).
3. Expected result: `Success. No rows returned`.
4. Check: left sidebar **Table Editor** should now list 5 tables:
   `workspaces`, `sessions`, `proposals`, `comments`, `decisions`.

The script is safe to run twice (every statement is `IF NOT EXISTS`).

## Step 3 — Copy the two values into `.env`

You need exactly two things:

| Value | Where it is in the Supabase dashboard | Goes into |
|---|---|---|
| **Project URL** — looks like `https://abcdefghijklmnop.supabase.co` | Gear icon **Project Settings** → **Data API** (older UI: **API**) → "Project URL". It is also the `abcdefghijklmnop` part of your dashboard's browser URL. | `SUPABASE_URL` |
| **Secret / service_role key** | **Project Settings** → **API Keys**. Either: tab **Legacy API keys** → `service_role` (long string starting with `eyJ...`) — click *Reveal* and copy; **or** tab **Publishable and secret keys** → *Create new secret key* → copy the `sb_secret_...` value (shown only once). Both work. | `SUPABASE_KEY` |

**Do NOT use** the `anon` / `sb_publishable_...` key. Row Level Security is enabled on the
tables with no policies, so that key is blocked on purpose. Only the server (Python) holds
the secret key; it never reaches the browser.

Then edit `.env` so the two lines read (one line each, no quotes, no spaces around `=`):

```
SUPABASE_URL=https://abcdefghijklmnop.supabase.co
SUPABASE_KEY=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9....        # or sb_secret_...
```

`.env` is in `.gitignore`, so the key never gets committed.

## Step 4 — Start and verify

```bash
cd ~/Desktop/sauvir
python3 server.py
```

Expected banner line (this is how you know Supabase is in use):

```
  Database : Supabase (abcdefghijklmnop.supabase.co)
```

If it still says `SQLite file ...`, one of the two values in `.env` is empty or the file is
not at the project root.

On this first start the server seeds the demo account (`demo@example.com / demo1234`) and
the two example proposals **into Supabase**. Verify in the Supabase **Table Editor**:
`workspaces` has 1 row, `proposals` has 2 rows.

Optional full check from a second terminal (server still running):

```bash
python3 scripts/demo_claude.py
```

Expected: 5 steps printed with no `AssertionError`, ending with "Done - open these in your
browser". Afterwards `proposals` in Supabase has 3 rows and `decisions` has 2.

Also: http://127.0.0.1:8000/health should show `"database": "Supabase (...)"`.

## If something fails — what the messages mean

The server stops at start-up and prints `Database problem:` followed by one of these:

| Message contains | Cause | Fix |
|---|---|---|
| `rejected the API key (HTTP 401)` | wrong key, or the `anon`/publishable key was used | paste the `service_role` or `sb_secret_...` key |
| `table 'workspaces' does not exist yet` / `PGRST205` | Step 2 not done | run `supabase/setup.sql` in the SQL Editor |
| `SUPABASE_URL should look like https://xxxx.supabase.co` | URL has a typo, `http://`, or a trailing path | copy "Project URL" exactly |
| `Cannot reach Supabase ... CERTIFICATE_VERIFY_FAILED` | macOS Python has no root certificates | run `/Applications/Python 3.x/Install Certificates.command`, or use Homebrew Python (`brew install python`) |
| `Cannot reach Supabase ... Name or service not known` | no internet / wrong project ref | check the URL in a browser: `https://<ref>.supabase.co/rest/v1/` should answer (even with an auth error) |
| `Data API` disabled / 404 on every table | Data API turned off in project settings | Project Settings → Data API → enable, make sure schema `public` is exposed (default) |

## Step 5 (later) — when hosting

On the hosting platform (Render / Railway / Fly.io) do not upload `.env`; set the same values
as **environment variables** in the platform's dashboard, plus:

```
SUPABASE_URL=https://abcdefghijklmnop.supabase.co
SUPABASE_KEY=...
SCOPESIGN_HOST=0.0.0.0
SCOPESIGN_BASE_URL=https://your-app.onrender.com     # optional, forces the links Claude returns
```

Start command: `python3 server.py` (the server reads the platform's `PORT` automatically).
The MCP URL for Claude's custom connector then becomes
`https://your-app.onrender.com/mcp/<token>` (token shown under **Connect to Claude**).

---

## Checklist

- [ ] Supabase project created (free tier)
- [ ] `supabase/setup.sql` run → 5 tables visible in Table Editor
- [ ] `SUPABASE_URL` pasted in `.env`
- [ ] `SUPABASE_KEY` (service_role / sb_secret_) pasted in `.env`
- [ ] `python3 server.py` banner shows `Database : Supabase (...)`
- [ ] Login works and the 2 seeded proposals appear in the dashboard and in Table Editor
- [ ] `python3 scripts/demo_claude.py` passes
- [ ] (later) same values set as environment variables on the hosting platform
