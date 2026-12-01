-- Status/progress are written by the trusted worker, never the browser.
create table public.workbench_jobs (
    id text primary key check (id ~ '^[0-9a-f]{32}$'),
    user_id uuid not null references auth.users(id) on delete cascade,
    instance_id uuid not null,
    status text not null check (status in ('pending', 'running', 'done', 'error', 'cancelled', 'interrupted')),
    spec jsonb not null check (jsonb_typeof(spec) = 'object'),
    progress jsonb not null check (jsonb_typeof(progress) = 'object'),
    rows integer not null default 0 check (rows >= 0),
    error text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    started_at timestamptz,
    finished_at timestamptz
);
create index workbench_jobs_user_created_idx on public.workbench_jobs (user_id, created_at desc, id desc);
create index workbench_jobs_active_instance_idx on public.workbench_jobs (instance_id)
    where status in ('pending', 'running');

create table public.workbench_watchlist (
    user_id uuid not null references auth.users(id) on delete cascade,
    code text not null check (code ~ '^[0-9]{6}$'),
    name text not null,
    market text not null check (market in ('SH', 'SZ', 'BJ', 'UNKNOWN')),
    pinyin text not null default '',
    supported boolean not null,
    added_at timestamptz not null default now(),
    primary key (user_id, code)
);

alter table public.workbench_jobs enable row level security;
alter table public.workbench_watchlist enable row level security;

revoke all on table public.workbench_jobs, public.workbench_watchlist from public, anon, authenticated, service_role;
grant select on table public.workbench_jobs, public.workbench_watchlist to authenticated;
grant select, insert, update on table public.workbench_jobs to service_role;
grant select, insert, update, delete on table public.workbench_watchlist to service_role;

create policy workbench_jobs_owner_read on public.workbench_jobs
    for select to authenticated using ((select auth.uid()) = user_id);
create policy workbench_watchlist_owner_read on public.workbench_watchlist
    for select to authenticated using ((select auth.uid()) = user_id);

-- No client INSERT/UPDATE/DELETE policies: the API uses verified user identity
-- and validates watchlist symbols against the source directory. No client can
-- fabricate a completed job, replace another user's row, or forge company data.
-- Result paths/credentials are intentionally absent. Download availability is
-- derived from this API instance's actual job-bound file, never stored as true.
