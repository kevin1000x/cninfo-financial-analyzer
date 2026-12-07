# History actions and production acceptance

## API behavior

- `POST /jobs/{id}/rerun`: owner only; no request body. Returns a new job ID
  using the stored complete parameters. The source record is preserved.
- `DELETE /jobs/{id}`: owner only; 204 after attachment and dedicated local
  output cleanup, followed by row deletion. A 503 leaves a retryable deletion
  marker. Unknown/other-owner IDs return 404; active jobs return 409.
- `deletion_pending`, `can_rerun`, and `rerun_unavailable_reason` explain the
  available UI actions. Old incomplete specifications cannot be safely rerun.
- Global worker capacity still applies. A full slot returns 429 without revealing
  another user's job. Same-job operations are serialized within the single API.

The delete operation is intentionally recoverable at intermediate stages, not a
cross-service database transaction. Storage deletion is idempotent; a retry can
finish row cleanup after a timeout or restart. Workers cannot rewrite a marked
row or re-upload its attachment. A successful deletion is permanent.

The post-delete Storage GET uses a new `cacheNonce` to bypass a previously
cached download; ordinary downloads keep their normal caching behavior. It
still requires the exact object-missing response before deleting the database
row. See [Supabase cache bypass documentation](https://supabase.com/docs/guides/storage/cdn/smart-cdn).

## Live acceptance protocol

Use a fresh gitignored, owner-restricted QA accounts file. Never add credentials,
Auth tokens, private Storage keys, emails, raw HTTP headers, or full response
bodies to the evidence directory. Test through both the original Pages proxy and
direct HF API. Run commands from the repository root with production backend and
Supabase configuration supplied through the existing secure environment.

```sh
python scripts/smoke_workbench.py --accounts-file .env.qa-history-actions.json \
  --api-base https://app.rgt7611lab.dpdns.org/api/proxy \
  --secondary-api-base https://rgt07-cninfo-financial-analyzer.hf.space \
  --evidence-dir /absolute/path/to/release-evidence
python scripts/smoke_workbench.py --accounts-file .env.qa-history-actions.json \
  --api-base https://app.rgt7611lab.dpdns.org/api/proxy \
  --secondary-api-base https://rgt07-cninfo-financial-analyzer.hf.space \
  --verify-history-actions --evidence-dir /absolute/path/to/release-evidence
```

The baseline must create an actual completed analysis and prove Alice can read
that exact job ID before Bob tries it. A query against an owner with no rows
cannot establish isolation. Check known-object status, stream, download, rerun,
mutation and deletion denial; confirm Alice's source and its bytes survive.
History-action acceptance reruns that source, checks a new ID and identical
saved parameters, waits for the real result, then deletes the new job and proves
its API record, database row and private Storage object are absent.

Record the expected HF commit, hardware/replica count and UTC timestamps before
and after an official non-factory restart, only when no analysis is active.
Never start a second local API against production. Then run:

```sh
python scripts/smoke_workbench.py --accounts-file .env.qa-history-actions.json \
  --api-base https://app.rgt7611lab.dpdns.org/api/proxy \
  --secondary-api-base https://rgt07-cninfo-financial-analyzer.hf.space \
  --verify-restart --evidence-dir /absolute/path/to/release-evidence
```

The restart mode uses fresh sign-ins and GET-only application probes. It must not
rewrite the watchlist, rerun, cancel or delete jobs. Preserve the exact before and
after XLSX bytes, SHA-256, file size and ZIP member list. A checksum copied from
one response is insufficient. Keep failed probe logs as well as successful ones.
Evidence logs use a field allowlist and route templates, not raw credentials or
server responses. After collecting browser evidence, sign QA sessions out and
run `--cleanup` against the same accounts file. Keep the sanitized evidence.

## Configuration and release evidence

Retain the reviewed HF plan, file-hash manifest, commit receipt, Pages deployment
ID, exact Git source SHA, CI URL, public `release.json` and observed runtime SHA.
Read back the existing Pages source settings to prove old production and preview
Git builds remain disabled. Read Auth Site URL and redirect allowlist directly;
both must remain `https://app.rgt7611lab.dpdns.org/`. Keep email confirmation enabled.
Admin-confirmed QA sign-in does not validate confirmation/recovery email delivery.

HF `/readyz` verifies basic readiness, not storage permissions or the full user
journey. Pages `/api/readyz` can be the SPA fallback; `/api/proxy/readyz` is not an
allowed proxy route. HF's release manifest is in its repository snapshot, not a
runtime `/release.json` endpoint. Validate response content, not HTTP 200 alone.

MCP-applied migrations can have different version timestamps. Compare migration
name and exact SQL body/hash before declaring a migration missing. Historical
mappings: source `20261201164213` -> database `20261201165008` (history), source
`20261201174434` -> database `20261201174632` (attachments), source
`20261202173410` -> database `20261202174245` (history actions). Retain the matching
SQL hashes in the deployment evidence. Use the Storage API, not SQL deletion
from `storage.objects`, to remove file bytes.

Use the compatible forward-fix recovery procedure in `INTEGRATION.md`; preserve
schema and objects. Local CI success and a manual release do not prove that the
optional automated production workflow has run.
