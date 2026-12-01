-- Only the server uploads/reads objects. No browser Storage policies or URLs.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('workbench-results', 'workbench-results', false, 20971520,
        array['application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'])
on conflict (id) do update set public = false, file_size_limit = excluded.file_size_limit,
    allowed_mime_types = excluded.allowed_mime_types;

alter table public.workbench_jobs
    add column artifact jsonb,
    add column artifact_status text not null default 'none'
        check (artifact_status in ('none', 'pending', 'stored', 'failed', 'missing')),
    add column artifact_error text,
    add constraint workbench_artifact_identity check (
        coalesce((artifact is null and artifact_status not in ('pending', 'stored')) or (
            jsonb_typeof(artifact) = 'object'
            and artifact->>'bucket' = 'workbench-results'
            and artifact->>'sha256' ~ '^[0-9a-f]{64}$'
            and artifact->>'key' = user_id::text || '/' || id || '/' || (artifact->>'sha256') || '.xlsx'
            and artifact->>'filename' = 'result-' || id || '.xlsx'
            and artifact->>'content_type' = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
            and jsonb_typeof(artifact->'size_bytes') = 'number'
            and (artifact->>'size_bytes') ~ '^[0-9]+$'
            and (artifact->>'size_bytes')::numeric between 1 and 20971520
        ), false)
    );

-- Existing owner RLS still applies, but object routing metadata is server-only.
revoke select on public.workbench_jobs from authenticated;
grant select (id, user_id, instance_id, status, spec, progress, rows, error,
              created_at, updated_at, started_at, finished_at, artifact_status, artifact_error)
    on public.workbench_jobs to authenticated;
-- Existing service_role SELECT/INSERT/UPDATE table grants include new columns.
-- Do not grant direct client access to storage.objects or create client policies.
