-- A failed delete remains visible and retryable across API restarts.
alter table public.workbench_jobs
    add column deletion_pending boolean not null default false;

grant select (deletion_pending) on public.workbench_jobs to authenticated;
grant delete on public.workbench_jobs to service_role;
-- Owner RLS and existing client write revocations remain unchanged. Server
-- updates require deletion_pending=false; final DELETE additionally requires
-- owner/id/deletion_pending=true after exact object deletion is confirmed.
