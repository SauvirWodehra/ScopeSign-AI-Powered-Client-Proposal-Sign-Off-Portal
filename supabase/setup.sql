-- ScopeSign database schema for Supabase (Postgres).
-- Run once: Supabase dashboard -> SQL Editor -> New query -> paste -> Run.
-- Safe to re-run (every statement is IF NOT EXISTS).

create table if not exists public.workspaces (
  id            bigint generated always as identity primary key,
  name          text not null,
  email         text not null unique,
  password_hash text not null,
  api_token     text not null unique,
  created_at    timestamptz not null default now()
);

create table if not exists public.sessions (
  token_hash   text primary key,
  workspace_id bigint not null references public.workspaces(id) on delete cascade,
  expires_at   timestamptz not null
);

create table if not exists public.proposals (
  id           bigint generated always as identity primary key,
  workspace_id bigint not null references public.workspaces(id) on delete cascade,
  slug         text not null unique,
  title        text not null,
  client_name  text not null default '',
  client_email text not null default '',
  summary      text not null default '',
  scope        jsonb not null default '[]'::jsonb,  -- [{title, description}]
  timeline     jsonb not null default '[]'::jsonb,  -- [{milestone, when}]
  line_items   jsonb not null default '[]'::jsonb,  -- [{name, description, quantity, unit_price, optional}]
  terms        text not null default '',
  currency     text not null default 'USD',
  valid_until  text,
  status       text not null default 'draft',       -- draft | published | approved | declined
  source       text not null default 'manual',      -- claude | manual
  view_count   integer not null default 0,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now(),
  published_at timestamptz
);

create table if not exists public.comments (
  id          bigint generated always as identity primary key,
  proposal_id bigint not null references public.proposals(id) on delete cascade,
  author_name text not null,
  body        text not null,
  created_at  timestamptz not null default now()
);

create table if not exists public.decisions (
  id             bigint generated always as identity primary key,
  proposal_id    bigint not null references public.proposals(id) on delete cascade,
  decision       text not null,                      -- approved | declined
  signer_name    text not null,
  signer_email   text not null default '',
  note           text not null default '',
  selected_items jsonb not null default '[]'::jsonb, -- indexes of optional line items the client picked
  total          numeric not null default 0,
  created_at     timestamptz not null default now()
);

create index if not exists idx_proposals_workspace on public.proposals(workspace_id, updated_at desc);
create index if not exists idx_comments_proposal  on public.comments(proposal_id, created_at);
create index if not exists idx_decisions_proposal on public.decisions(proposal_id, created_at desc);

-- The Python server uses the service_role / secret key, which bypasses RLS.
-- Enabling RLS with no policies simply blocks the public "anon" key from
-- reading these tables directly.
alter table public.workspaces enable row level security;
alter table public.sessions   enable row level security;
alter table public.proposals  enable row level security;
alter table public.comments   enable row level security;
alter table public.decisions  enable row level security;
