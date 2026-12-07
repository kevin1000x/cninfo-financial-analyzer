# CNINFO workbench integration and releases

This branch combines the CNINFO API and React web application while keeping
FinAudit's evaluation and source authority in its original repository.
The backend remains at repository root; the frontend lives in `web/`.

## Source versions

`release-lock.json` is the single source for upstream commits. The 2026-12-02
alignment uses frontend `c54a3e8faa8dac450620ad5945b889e69eb76fbb` and FinAudit
`4b08fb0d790338968e83e80444bc83f3a4e6f9a0`. The frontend's new `.design-sync/`
public previews and guidance are preserved alongside the integrated application.
FinAudit's new metric-basis selection and verification fixes come from its Git
objects; no private local workshop files are imported. The frontend was imported using
`git subtree add --prefix web ... --squash`, preserving its upstream snapshot
identity. Backend Git history remains intact. No remote repository was deleted,
renamed, or made private/public by this integration.

FinAudit is not copied from the developer's working tree. Prepare its runtime
from the pinned Git objects:

```sh
git clone https://github.com/kevin1000x/finaudit-agent.git .finaudit-source
python scripts/prepare_finaudit.py --source .finaudit-source
docker build -t cninfo-workbench .
```

The preparation command refuses an existing output directory. For another
reviewed build use a new `--output` path; do not point it at a project directory.
The runtime includes only upstream Docker COPY targets plus LICENSE. A manifest
records the SHA-256 of each exported file. Frozen evaluation files retain their
original bytes; workshop records and raw PDFs are excluded.

## Deployment layout

Cloudflare Pages continues to serve the frontend, and the existing HF Space
continues to host the API. A monorepo does not require moving either host.
The canonical website is **https://app.rgt7611lab.dpdns.org/**; the API is
**https://rgt07-cninfo-financial-analyzer.hf.space**.
`https://cninfo-analyzer-web.pages.dev/` remains the Cloudflare platform alias,
not the canonical Auth callback. Local previews are optional
development tools and are not the production login destination.

| Setting | Value |
| --- | --- |
| Pages root directory | `web` |
| Pages build command | `npm run build` |
| Pages output directory | `dist` |
| Backend Docker build context | repository root |
| Backend HTTP port | `7860` |
| Deployment readiness probe | `/readyz` must return 200 |

The root `workbench-verify` workflow runs frontend checks, backend checks,
release-guard tests, and an image build **from the exact staged HF upload files**.
Both CI and release read the FinAudit SHA from `release-lock.json`; no second
hard-coded checkout SHA is maintained. `web/.github/workflows/` is retained as upstream
history context; GitHub only discovers workflows in the repository root.

## Supabase account configuration

Create an Auth project in the selected organization. The frontend only receives
the project URL and publishable key. Never give it a service-role/secret key.

Frontend build variables:

```dotenv
VITE_AUTH_MODE=supabase
VITE_SUPABASE_URL=https://PROJECT_REF.supabase.co
VITE_SUPABASE_PUBLISHABLE_KEY=sb_publishable_REPLACE_ME
```

Backend runtime variables:

```dotenv
AUTH_MODE=supabase
SUPABASE_URL=https://PROJECT_REF.supabase.co
SUPABASE_PUBLISHABLE_KEY=sb_publishable_REPLACE_ME
REQUIRE_AUDIT=1
FINAUDIT_API_TOKEN=SERVER_SIDE_ONLY
SUPABASE_SERVICE_ROLE_KEY=SERVER_SIDE_ONLY
```

Pages Functions runtime variables:

```dotenv
AUTH_MODE=supabase
API_BASE=https://rgt07-cninfo-financial-analyzer.hf.space
AUDIT_API_BASE=https://rgt07-cninfo-financial-analyzer.hf.space/audit
AUDIT_API_TOKEN=SERVER_SIDE_ONLY
```

`AUDIT_API_TOKEN` must match the backend's `FINAUDIT_API_TOKEN`. Leave
`AUDIT_PLATFORM_TOKEN` unset for this public HF Space. The user Authorization
header must reach the API; a shared server token must not replace it.

In Supabase Auth URL Configuration, set **Site URL** to
`https://app.rgt7611lab.dpdns.org/` and set the **Redirect URLs** allowlist to
that same exact URL. Do not add localhost, preview wildcards, or `#/audit` for
the production project. Both registration confirmation and password recovery
use this root URL explicitly. Supabase processes callback tokens with
`detectSessionInUrl` before the app is shown; the app must not rewrite the
callback fragment to a view route. After `PASSWORD_RECOVERY`, users set their
new password through `updateUser`.

Enable email/password sign-up and keep email verification enabled. This internal
team trial does not configure custom SMTP. Admin-confirmed QA accounts validate
password sign-in and ownership enforcement, not email delivery. Actual confirmation
and password-recovery email delivery must be recorded separately for team inboxes;
public email rollout is outside this trial. Do not disable
verification to make a smoke test pass. Production acceptance requires the
new frontend and API deployed with these settings, actual confirmation/recovery
emails returning to the formal site, and a live two-account isolation check.
A configured Supabase project or successful local build alone does not mean
the production site has been integrated or these live flows have passed.

Supabase Auth manages account records. The workbench migration creates
`workbench_jobs` and `workbench_watchlist`; both enforce owner-scoped RLS and
allow browser sessions only to read their own rows. The API writes trusted
worker state and validated stock entries using a **server-only**
`SUPABASE_SERVICE_ROLE_KEY` or `SUPABASE_SECRET_KEY`. Never expose either through
Pages build variables. Apply the reviewed SQL migration and configure that
secret on the existing HF Space before publishing the new backend.

Job history and watchlists persist in Postgres. Completed Excel results are
uploaded to the private Supabase Storage bucket `workbench-results`, with a
20 MiB per-file limit and XLSX-only content type. Apply
`supabase/migrations/20261201174434_workbench_result_artifacts.sql` before the
backend release; it adds the artifact metadata and creates the restricted
bucket. The existing server-only Supabase credential handles uploads and
owner-checked downloads. No public URLs or browser Storage policies are needed.
See the [Supabase private-bucket model](https://supabase.com/docs/guides/storage/buckets/fundamentals).

The UI distinguishes saved attachments, an in-progress save, and a failed save.
An attachment is durable only after upload and its metadata write both succeed.
Downloads validate the owner, content size and SHA-256. Backend restarts retain
saved downloads; temporary Storage failures return 503 so they can be retried.
Files already lost before this migration cannot be recovered from summary
records alone. Older rows still resolve company names from the cached CNINFO
directory; newly submitted tasks retain the canonical names in their spec.

The single compute slot, running worker and SSE logs remain instance-local. On
the first store access a new instance marks prior-instance unfinished jobs as
interrupted, retaining actual completed report counts. Do not run a second API
instance against this production database: reconciliation assumes one active
API instance, including during a local preview. Failed trusted writes are
exposed as unsaved history, rather than claimed as durable persistence.

History supports rerunning a completed, failed, cancelled or interrupted task
as a new job using its saved configuration. The original record and attachment
remain unchanged. Running tasks must finish or be cancelled first. New records
save a versioned, complete rerun specification; older records lacking those fields
and custom local CSV references require explicit reconfiguration, rather than
silently using different financial data. Rerunning the same parameters does not
promise byte-identical analysis if upstream reports or data have changed.

Deleting a task first persists a deletion marker, then removes its exact private
Storage object through the Storage API, confirms that object is absent, cleans
its dedicated local output directory, and finally removes the history row.
Shared report/financial caches and other jobs are untouched. A temporary failure
returns a retryable error and retains the marked record across restarts. Downloads
and reruns are blocked while deletion is pending. Apply
`supabase/migrations/20261202173410_workbench_history_actions.sql` before releasing
this backend; browser clients retain read-only owner RLS access. Account deletion
is a separate operation: Auth deletion alone does not remove Storage bytes.

Follow [the history acceptance protocol](docs/HISTORY-ACTIONS.md) for live checks.
Retain sanitized request logs, actual before/after downloads, their hashes,
platform restart observations, and release receipts before cleaning QA data.
`--verify-restart` performs read-only application checks; acquiring new Auth
sessions is the only required session write. It must not seed the watchlist.

### Optional local development

Local Vite/FastAPI settings are documented separately in `web/README.md` and
commented in `web/.env.example`. They support code checks and API development;
they do not change the production Auth Site URL or callback allowlist. This
build always sends auth emails back to the formal site, including when opened
from a local preview. Use the deployed site for email-flow acceptance.

## Authorization and migration

`AUTH_MODE=legacy` keeps existing local behavior for compatibility. A production
account deployment must explicitly set `supabase` on both API and Pages.
Missing Supabase configuration fails closed. The backend validates access tokens
with the Auth service, then checks task ownership for status, SSE, download, and
cancellation. Busy responses do not reveal another user's task id. Audit calls
also require the user session and the existing internal FinAudit token.

An in-progress legacy job has no authenticated owner. Complete or cancel it
before switching modes; restarting clears the live worker registry while keeping persisted history. Switch
the API and Pages configuration together. Test anonymous rejection, account A/B
isolation, token expiry, SSE reconnect, authenticated download, and logout before
routing production users to the new branch.

## Known scope and release blockers

- Stock search uses CNINFO's actual code/name/pinyin fields and cached directory.
  Search coverage and financial-verification coverage are different. Unsupported
  markets must be marked; they must not silently be sent to a different market.
- FinAudit remains pinned to its existing two verified company-year datasets.
  Its prior correctness/evaluation findings are documented in the review; this
  integration does not fix or revalidate its research claims.
- There is still one global CPU task slot. User isolation does not add a queue or
  per-user rate limit. Add quotas/rate limits before public scale-up.
- Deployments, remote repository changes, and a live two-account login exercise
  are not implied by a successful local build.

## One source for production deployment

The existing Pages project is `cninfo-analyzer-web`; do not create another
project or change either domain. Its old standalone frontend repository must
retain `production_deployments_enabled=false` and
`preview_deployment_setting=none`. `scripts/check_pages_target.py` checks both
settings and the existing canonical domain before a CI release, without writing
any configuration. This prevents an old repository push from replacing the
monorepo's frontend. Keep the original repositories and their history intact.

CI and release staging use `$RUNNER_TEMP/cninfo-release`, outside the checkout.
The root `workbench-release` workflow is an explicit `workflow_dispatch` entry
point on `main`, with `source_sha` set to the full current main SHA. It refuses a
stale source or a commit without successful `workbench-verify` CI. It serializes
production releases, stages HF and builds Pages from that same commit, waits for
the new HF runtime and anonymous-access checks, then deploys `web/dist` plus
Pages Functions to the existing project through pinned Wrangler. Finally it
checks the canonical site's `release.json` source SHA.

For that workflow, repository Actions configuration must provide:

| Kind | Name | Purpose |
| --- | --- | --- |
| Secret | `HF_TOKEN` | Write the existing HF Space only |
| Secret | `CLOUDFLARE_API_TOKEN` | Existing account/project Pages Write and account read |
| Variable | `CLOUDFLARE_ACCOUNT_ID` | Existing Pages account |
| Variable | `SUPABASE_URL` | Existing production Auth project URL |
| Variable | `SUPABASE_PUBLISHABLE_KEY` | Public frontend build key |

These workflow credentials are separate from the application's existing
`FINAUDIT_API_TOKEN` / `AUDIT_API_TOKEN`. The release tools never modify Space
settings, existing application secrets, Supabase settings or Pages domains.
Adding a workflow does not itself configure its credentials or prove that a
production release has happened. A current local cached HF/Wrangler login may
be used for the coordinated manual path below instead.

### Reproducible local release preparation

Start from a clean committed checkout; uncommitted tracked source is rejected.
Use a new staging directory for each attempt. `build/finaudit` is an immutable
export: if it already exists for this pin, verify it rather than deleting it.
For a new pin, prepare a fresh checkout/output; never clear a user's directory.
Clone the upstream into `.finaudit-source` as shown above before preparing its
runtime; the commands do not depend on a developer's sibling work directory.

```sh
python scripts/prepare_finaudit.py --source .finaudit-source
python deploy/verify_finaudit_payload.py build/finaudit release-lock.json
python scripts/prepare_hf_release.py --output build/hf-stage --manifest build/hf-manifest.json
python scripts/prepare_hf_release.py --output build/hf-stage --manifest build/hf-manifest.json --verify
python -m pip install -r runtime/release-tools.txt
python scripts/publish_hf_release.py --stage build/hf-stage --manifest build/hf-manifest.json --write-plan build/hf-plan.json
```

`runtime/hf-space.README.md` preserves the existing Space's YAML SDK, port and
license metadata. The publishing preflight compares that YAML with the live
Space before allowing a commit. The upload contains only the reviewed Docker
runtime inputs, verified FinAudit payload, licenses and `release.json`. Git
history, `.env`, cookies, raw PDFs, results, tests, private notes and web
`node_modules` are excluded. A manifest outside the upload directory records
every file hash and the source Git commit. Known key shapes and local-account
paths stop preparation; that additional scan is not a universal secret detector.

### Coordinated publish commands

After reviewing the generated plan and the CI result for this exact source:

```sh
python scripts/publish_hf_release.py --stage build/hf-stage --manifest build/hf-manifest.json --apply-plan build/hf-plan.json --receipt build/hf-receipt.json
python scripts/check_hf_release.py --receipt build/hf-receipt.json --wait-seconds 900
```

The HF commit uses an optimistic parent SHA and explicit manifest-listed Add
operations, with no remote deletions. A receipt is created before the commit
request. If a network error leaves the commit outcome uncertain, inspect live
HF HEAD and the receipt first; do not retry blindly. Changed source bytes,
configuration, metadata or HEAD require a new reviewed plan.

For Pages, the build must receive the public production variables documented
above; do not put service credentials in `VITE_*` values:

```sh
cd web
npm ci
npm run build
cp ../build/hf-stage/release.json dist/release.json
npx --yes wrangler@4.129.0 pages deploy dist --project-name cninfo-analyzer-web --branch main --commit-hash "$(git rev-parse HEAD)"
```

Run Wrangler from `web/` so it discovers `web/functions`; uploading `dist`
from an unrelated working directory could omit the server proxies. The public
`release.json` on Pages and the HF snapshot links the deployment to one exact
source and FinAudit pin. Preserve `build/hf-manifest.json`, plan, receipt and the
Pages deployment ID in the release record. Check the canonical site's manifest,
login/callback, company lookup, analysis/SSE/download and two-user isolation.
HF readiness and successful upload responses alone do not certify those flows.

### Current limitations

The root workflow does not make research/evaluation claims for upstream FinAudit.
For the pinned upstream commit, [gates run 45563196328](https://github.com/kevin1000x/finaudit-agent/actions/runs/45563196328)
passed the Python 3.11/3.13 correctness and frozen-set jobs. Its supply-chain job
failed because AKShare's monthly downloads (1,245,897) were below that project's
3,000,000 threshold; the job's MIT and installed-distribution license checks
passed. That download-volume condition must not be represented as a passed
check by this integration. Runtime pins preserve the accepted upstream source, while
CNINFO CI separately checks the exported service and image compatibility.


### Compatible recovery after schema changes

Recover by preparing a reviewed forward fix on current `main`, preserving the
history/artifact/deletion columns, private bucket and existing objects. Publish
that new source through the same single-instance HF then Pages procedure. Do not
blindly restore source `f6c707d` / HF `aa01e89`: that earlier API does not understand
persistent attachments and can expose internal artifact metadata in owner
summaries or return expired downloads. An arbitrary old Pages/API pairing is
also not a validated rollback. Do not down-migrate or drop persistent data to
make an old binary run. Pause new analysis submissions during an incident if
needed; do not start a second API against this database.

As of the 2026-12-03 acceptance, production uses the coordinated manual path.
`workbench-verify` CI and manual publish receipts are independent evidence;
the presence of `.github/workflows/release.yml` is not evidence that automated production
publishing has run or that GitHub deployment credentials are configured.
Framework-detection emails do not authorize changing the hosting topology.
