"""
FastAPI entrypoint for the cninfo-analyzer web frontend.

Routes:
  GET  /healthz                   liveness probe (no auth)
  GET  /readyz                    auth configuration and audit mount readiness
  GET  /stocks?q=...              cached public name/code/source-pinyin directory
  POST /jobs                      create a streaming analysis job
  GET  /jobs/{id}                 job status snapshot
  GET  /jobs/{id}/stream          SSE: log lines + done/error events,
                                  replays history for late connections
  GET  /jobs/{id}/result          download the master_summary xlsx
  POST /jobs/{id}/cancel          terminate a running job and free the slot

  GET  /audit/coverage            finaudit: what data is actually covered
  POST /audit/answer              finaudit: one question -> one figure + evidence
                                  Registered only when the finaudit payload is
                                  present AND FINAUDIT_API_TOKEN is set.
                                  See api/audit_mount.py -- it is deployed here,
                                  not developed here.

Auth:
  AUTH_MODE=supabase validates user access tokens with Supabase Auth and scopes
  every /jobs* operation to that user's id. /audit/* also requires that user
  session in addition to its separate X-Finaudit-Token service credential.
  AUTH_MODE=legacy (default) retains the existing shared-token behavior:
  Set API_TOKEN in the environment to require Authorization: Bearer <token>
  on every /jobs* route. Unset/empty means anonymous (local dev).

  /audit/* is always fail-closed: it wants X-Finaudit-Token matching
  FINAUDIT_API_TOKEN, and without that variable the routes do not exist.

Run locally:
  uvicorn api.main:app --reload --port 8000
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sse_starlette.sse import EventSourceResponse

from .audit_mount import mount_audit_routes
from .artifact_storage import (
    MAX_BYTES, ArtifactMissing, ArtifactUnavailable, get_artifact_storage, public_artifact, validate_metadata,
)
from .auth import Principal, auth_configured, auth_mode, require_user
from .progress import interrupted_progress
from .job_locks import job_action_lock
from .local_outputs import cleanup_job_outputs
from .workbench_store import StoreUnavailable, get_store
from src.stock_catalog import CatalogUnavailable, StockCatalog
from .runner import (
    JobAlreadyRunning,
    JobNotCancellable,
    JobSpec,
    JobState,
    RERUN_FIELDS,
    job_record,
    history_actions,
    job_summary,
    persist_job_state,
    registry,
    start_job,
    subscribe,
    unsubscribe,
)


ALLOWED_REPORT_TYPES = {"annual", "semi_annual", "quarterly"}
STOCK_CODE_RE = re.compile(r"^[0-9]{6}$")
MIN_YEAR = 1990
MAX_TASKS = 100
ALLOWED_FIN_CSV_ROOTS = ("examples", "data")
ALLOWED_FINANCIAL_DATA_SOURCES = {"none", "akshare"}


app = FastAPI(title="cninfo-analyzer web API", version="0.2.0")

allowed_origins = os.environ.get(
    "API_ALLOWED_ORIGINS",
    "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173",
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in allowed_origins if o.strip()],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


# Second, unrelated service sharing this container. No-op unless its payload
# was copied in and FINAUDIT_API_TOKEN is set; see api/audit_mount.py.
app.state.audit_enabled = mount_audit_routes(app)


stock_catalog = StockCatalog(Path(os.environ.get("STOCK_CATALOG_CACHE", "data/dictionaries/stock_catalog.json")))


@app.exception_handler(StoreUnavailable)
async def store_unavailable_handler(_request, _error):
    return JSONResponse(status_code=503, content={"detail": str(StoreUnavailable())})


@app.exception_handler(ArtifactUnavailable)
async def artifact_unavailable_handler(_request, _error):
    return JSONResponse(status_code=503, content={"detail": str(ArtifactUnavailable())})


@app.exception_handler(ArtifactMissing)
async def artifact_missing_handler(_request, _error):
    return JSONResponse(status_code=410, content={"detail": str(ArtifactMissing())})


def signed_in_user(principal: Principal) -> str:
    if principal.user_id is None:
        raise HTTPException(status_code=401, detail="sign in required")
    return principal.user_id


def historical_record(job_id: str, principal: Principal) -> dict:
    if principal.user_id is None or not re.fullmatch(r"[0-9a-f]{32}", job_id):
        raise HTTPException(status_code=404, detail="job not found")
    record = get_store().get_job(job_id, principal.user_id)
    if not record:
        raise HTTPException(status_code=404, detail="job not found")
    return record


def historical_job(job_id: str, principal: Principal) -> dict:
    return historical_summary(historical_record(job_id, principal))


def company_names(codes: list[str]) -> dict:
    try:
        return stock_catalog.names(codes)
    except CatalogUnavailable:
        return {}


def historical_summary(record: dict) -> dict:
    summary = {key: value for key, value in record.items() if key not in {"user_id", "instance_id"}}
    summary["spec"] = dict(summary["spec"])
    names = dict(summary["spec"].get("company_names", {}))
    missing = [code for code in summary["spec"]["company_codes"] if not names.get(code)]
    if missing:
        names.update(company_names(missing))
    summary["spec"]["company_names"] = names
    if summary["status"] == "interrupted":
        summary["progress"] = interrupted_progress(summary["progress"])
    if record.get("artifact"):
        validate_metadata(record["artifact"], record["user_id"], record["id"])
    summary.update(public_artifact(record))
    summary.update(history_actions(record))
    if summary["status"] == "done" and summary["artifact_status"] == "none":
        summary["artifact_status"] = "missing"
    summary.update(download_available=summary["status"] == "done" and summary["artifact_durable"]
                   and not summary["deletion_pending"],
                   history_saved=True, history_syncing=False,
                   result_path=None, history_length=0)
    if summary["deletion_pending"]:
        summary["artifact_durable"] = False
    return summary


def owned_job(job_id: str, principal: Principal) -> JobState:
    job = registry.get(job_id)
    if not job:
        ensure_not_deleting(historical_record(job_id, principal))
        raise HTTPException(status_code=410, detail="此任务运行实例已结束，历史与已保存附件仍可查看，实时日志已过期。")
    if job.owner_id != principal.user_id:
        # A guessed id must not disclose whether another user's job exists.
        raise HTTPException(status_code=404, detail="job not found")
    ensure_not_deleting(job_record(job))
    return job


def ensure_not_deleting(record: dict) -> None:
    if record.get("deletion_pending"):
        raise HTTPException(status_code=409, detail="任务正在删除，请重试完成删除。")


def _max_year() -> int:
    return datetime.now(timezone.utc).year + 1


class CreateJobRequest(BaseModel):
    company_codes: List[str] = Field(..., min_length=1, max_length=100)
    years: List[int] = Field(..., min_length=1, max_length=20)
    report_types: List[str] = Field(default_factory=lambda: ["annual"])
    financial_data_csv: Optional[str] = None
    financial_data_source: str = "none"
    delete_pdf: bool = True
    save_parsed_text: bool = True

    @field_validator("company_codes")
    @classmethod
    def _validate_codes(cls, v: List[str]) -> List[str]:
        bad = [c for c in v if not STOCK_CODE_RE.match(c or "")]
        if bad:
            raise ValueError(
                f"invalid stock_code(s) {bad[:5]}; must be exactly 6 digits"
            )
        if any(c.startswith(("4", "8", "92")) or c[0] not in "02369" for c in v):
            raise ValueError("unsupported market; only SH/SZ stock codes are supported")
        return list(dict.fromkeys(v))

    @field_validator("years")
    @classmethod
    def _validate_years(cls, v: List[int]) -> List[int]:
        upper = _max_year()
        bad = [y for y in v if y < MIN_YEAR or y > upper]
        if bad:
            raise ValueError(
                f"years out of range [{MIN_YEAR}, {upper}]: {bad[:5]}"
            )
        return list(dict.fromkeys(v))

    @field_validator("report_types")
    @classmethod
    def _validate_report_types(cls, v: List[str]) -> List[str]:
        bad = [t for t in v if t not in ALLOWED_REPORT_TYPES]
        if bad:
            raise ValueError(
                f"invalid report_types {bad}; allowed: {sorted(ALLOWED_REPORT_TYPES)}"
            )
        return list(dict.fromkeys(v))

    @field_validator("financial_data_csv")
    @classmethod
    def _validate_fin_csv(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        candidate = Path(v)
        if candidate.is_absolute():
            raise ValueError("financial_data_csv must be a relative path")
        cwd = Path.cwd().resolve()
        resolved = (cwd / candidate).resolve()
        allowed_roots = [(cwd / root).resolve() for root in ALLOWED_FIN_CSV_ROOTS]
        if not any(_is_within(resolved, root) for root in allowed_roots):
            raise ValueError(
                f"financial_data_csv must live under {list(ALLOWED_FIN_CSV_ROOTS)}"
            )
        if not resolved.exists():
            raise ValueError(f"financial_data_csv not found: {v}")
        return str(resolved)

    @field_validator("financial_data_source")
    @classmethod
    def _validate_financial_data_source(cls, v: str) -> str:
        if v not in ALLOWED_FINANCIAL_DATA_SOURCES:
            raise ValueError(
                "financial_data_source must be one of "
                f"{sorted(ALLOWED_FINANCIAL_DATA_SOURCES)}"
            )
        return v

    @model_validator(mode="after")
    def _validate_total_tasks(self):
        total = len(self.company_codes) * len(self.years) * len(self.report_types)
        if total > MAX_TASKS:
            raise ValueError(
                f"total tasks {total} exceeds limit {MAX_TASKS}"
            )
        return self


def _is_within(child: Path, root: Path) -> bool:
    try:
        child.relative_to(root)
        return True
    except ValueError:
        return False


class CreateJobResponse(BaseModel):
    job_id: str
    status: str


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


@app.get("/readyz")
def readyz():
    """Configuration readiness, deliberately separate from liveness."""
    audit_required = os.environ.get("REQUIRE_AUDIT", "0").strip().lower() in {"1", "true"}
    checks = {
        "auth_configured": auth_configured(),
        "audit_mounted": bool(app.state.audit_enabled),
        "audit_required": audit_required,
    }
    try:
        if auth_mode() == "supabase":
            get_store()
        checks["history_configured"] = True
    except (StoreUnavailable, HTTPException):
        checks["history_configured"] = False
    ready = (checks["auth_configured"] and checks["history_configured"]
             and (not audit_required or checks["audit_mounted"]))
    return JSONResponse({"ready": ready, "checks": checks}, status_code=200 if ready else 503)


@app.get("/stocks")
def search_stocks(q: str = Query("", max_length=64), limit: int = Query(20, ge=1, le=50)) -> dict:
    """Public cached directory; financial tasks still require the configured auth."""
    try:
        return stock_catalog.search(q, limit)
    except CatalogUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None


@app.get("/me/jobs")
def my_jobs(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
            principal: Principal = Depends(require_user)) -> dict:
    user_id = signed_in_user(principal)
    records, total = get_store().list_jobs(user_id, limit, offset)
    items = []
    for record in records:
        live = registry.get(record["id"])
        items.append(job_summary(live) if live and live.owner_id == user_id else historical_summary(record))
    return {"items": items, "total": total}


@app.get("/me/watchlist")
def my_watchlist(principal: Principal = Depends(require_user)) -> dict:
    user_id = signed_in_user(principal)
    return {"items": get_store().list_watchlist(user_id)}


@app.put("/me/watchlist/{code}")
def put_watchlist(code: str, principal: Principal = Depends(require_user)) -> dict:
    user_id = signed_in_user(principal)
    if not STOCK_CODE_RE.fullmatch(code):
        raise HTTPException(status_code=422, detail="股票代码必须为六位数字")
    try:
        matches = stock_catalog.search(code, 20)["items"]
    except CatalogUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    stock = next((item for item in matches if item["code"] == code), None)
    if stock is None:
        raise HTTPException(status_code=404, detail="证券目录中未找到该公司")
    return get_store().put_watchlist(user_id, stock)


@app.delete("/me/watchlist/{code}", status_code=204)
def delete_watchlist(code: str, principal: Principal = Depends(require_user)) -> Response:
    user_id = signed_in_user(principal)
    if not STOCK_CODE_RE.fullmatch(code):
        raise HTTPException(status_code=422, detail="股票代码必须为六位数字")
    get_store().delete_watchlist(user_id, code)
    return Response(status_code=204)


@app.post("/jobs", response_model=CreateJobResponse)
async def create_job(
    req: CreateJobRequest,
    principal: Principal = Depends(require_user),
) -> CreateJobResponse:
    spec = JobSpec(
        company_codes=req.company_codes,
        years=req.years,
        report_types=req.report_types,
        financial_data_csv=req.financial_data_csv,
        financial_data_source=req.financial_data_source,
        delete_pdf=req.delete_pdf,
        save_parsed_text=req.save_parsed_text,
        company_names=await asyncio.to_thread(company_names, req.company_codes),
    )
    return await asyncio.to_thread(start_request_job, spec, principal, asyncio.get_running_loop())


def start_request_job(spec: JobSpec, principal: Principal, loop) -> CreateJobResponse:
    try:
        job = start_job(spec, owner_id=principal.user_id, loop=loop)
    except JobAlreadyRunning as exc:
        detail = {"error": "another job is already running"}
        active = registry.get(exc.running_id)
        if active and active.owner_id == principal.user_id:
            detail["running_job_id"] = exc.running_id
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=detail,
        )
    return CreateJobResponse(job_id=job.id, status=job.status)


@app.post("/jobs/{job_id}/rerun", response_model=CreateJobResponse)
async def rerun_job(job_id: str, principal: Principal = Depends(require_user)) -> CreateJobResponse:
    # A thread RLock is not an async-task lock: keep the whole source action on
    # one worker thread, including creating the new job, without any await.
    return await asyncio.to_thread(rerun_job_locked, job_id, principal, asyncio.get_running_loop())


def rerun_job_locked(job_id: str, principal: Principal, loop) -> CreateJobResponse:
    signed_in_user(principal)
    with job_action_lock(job_id):
        record = historical_record(job_id, principal)
        live = registry.get(job_id)
        if live and live.deletion_pending:
            record["deletion_pending"] = True
        actions = history_actions(record, worker_active=registry.running_id() == job_id)
        if not actions["can_rerun"]:
            raise HTTPException(status_code=409, detail=actions["rerun_unavailable_reason"])
        saved = record["spec"]
        if saved["financial_data_csv"] not in {None, "examples/financial_data.csv"}:
            raise HTTPException(status_code=409, detail="此历史的财务数据引用不可重跑，请重新配置。")
        try:
            request = CreateJobRequest(**{key: saved[key] for key in RERUN_FIELDS})
        except ValueError:
            raise HTTPException(status_code=409, detail="此历史配置已不可用，请重新配置分析。") from None
        spec = JobSpec(**request.model_dump(), company_names=company_names(request.company_codes))
        return start_request_job(spec, principal, loop)


@app.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: str, principal: Principal = Depends(require_user)) -> Response:
    user_id = signed_in_user(principal)
    with job_action_lock(job_id):
        record = historical_record(job_id, principal)
        live = registry.get(job_id)
        if (record["status"] in {"pending", "running"} or registry.running_id() == job_id
                or (live is not None and live.status in {"pending", "running"})):
            raise HTTPException(status_code=409, detail="任务仍在运行，请等待结束或先取消。")
        with live.persistence_lock if live else nullcontext():
            # Freeze old object references even if the DB response is lost.
            # Storage is never touched until the durable marker is confirmed.
            if live:
                live.deletion_pending = True
            store = get_store()
            record = store.begin_delete(job_id, user_id)
            if record.get("artifact"):
                get_artifact_storage().delete(record["artifact"], user_id, job_id)
            cleanup_job_outputs(job_id, live.result_path if live else None)
            store.delete_job(job_id, user_id)
            registry.discard(job_id)
    return Response(status_code=204)


@app.get("/jobs/{job_id}")
def get_job(job_id: str, principal: Principal = Depends(require_user)) -> dict:
    with job_action_lock(job_id):
        return job_snapshot(job_id, principal)


def job_snapshot(job_id: str, principal: Principal) -> dict:
    if registry.get(job_id) is None:
        record = historical_record(job_id, principal)
        if (not record.get("deletion_pending") and record["status"] == "done"
                and record.get("artifact") and record.get("artifact_status") != "stored"):
            try:
                read_stored_artifact(record)
            except ArtifactMissing:
                pass
        return historical_summary(record)
    job = registry.get(job_id)
    assert job is not None
    if job.owner_id != principal.user_id:
        raise HTTPException(status_code=404, detail="job not found")
    if not job.deletion_pending and (not job.history_saved or (job.status == "done" and not job.artifact_committed)):
        # Idempotently retry the trusted worker snapshot, never client data.
        persist_job_state(job)
    return {
        **job_summary(job),
        "result_path": job.result_path,
        "history_length": len(job.history),
    }


@app.get("/jobs/{job_id}/stream")
async def stream_job(job_id: str, principal: Principal = Depends(require_user)):
    # Historical lookup may call PostgREST. Keep that I/O off the event loop;
    # snapshot/subscription below remain on the loop for their atomicity.
    job = await asyncio.to_thread(owned_job, job_id, principal)

    async def event_source():
        # Snapshot history and register subscriber atomically — no `await`
        # between these two lines, so a concurrent _publish on the loop
        # cannot interleave (asyncio is single-threaded per loop).
        snapshot = list(job.history)
        already_finished = job.finished.is_set()
        queue = None if already_finished else subscribe(job)

        # Every payload carries a job-global monotonic id stamped by
        # runner._publish. EventSource surfaces it to the browser as
        # MessageEvent.lastEventId, which lets the frontend drop the replayed
        # prefix after an auto-reconnect. The id must come from the payload
        # and not from a per-connection counter: history is a capped deque,
        # so index-derived numbering renumbers the same event once a job
        # exceeds HISTORY_CAP and dedupe would both miss and over-match.
        def sse(payload: Dict[str, Any]) -> Dict[str, str]:
            event_type = payload.get("type", "log")
            return {
                "event": event_type,
                "data": json.dumps(payload, ensure_ascii=False),
                "id": str(payload["seq"]),
            }

        try:
            for payload in snapshot:
                yield sse(payload)

            if already_finished:
                tail = snapshot[-1] if snapshot else None
                if not tail or tail.get("type") != "eof":
                    yield sse({"type": "eof", "seq": job.event_seq + 1})
                return

            assert queue is not None
            while True:
                payload = await queue.get()
                yield sse(payload)
                if payload.get("type") == "eof":
                    return
        finally:
            if queue is not None:
                unsubscribe(job, queue)

    # ping=15 emits SSE comments at the wire level (not via our generator),
    # so heartbeat traffic never enters job.history and never replays on
    # reconnect. Required to keep Cloudflare Tunnel and other intermediate
    # proxies from closing idle SSE connections.
    return EventSourceResponse(event_source(), ping=15)


@app.get("/jobs/{job_id}/result")
def download_result(job_id: str, principal: Principal = Depends(require_user)):
    with job_action_lock(job_id):
        return job_result(job_id, principal)


def job_result(job_id: str, principal: Principal):
    if registry.get(job_id) is None:
        record = historical_record(job_id, principal)
        ensure_not_deleting(record)
        if record["status"] != "done":
            raise HTTPException(status_code=409, detail="job not ready")
        return artifact_response(record)
    job = owned_job(job_id, principal)
    if job.status != "done" or not job.result_path:
        raise HTTPException(
            status_code=409, detail=f"job not ready: status={job.status}"
        )

    if job.owner_id and not job.artifact_committed:
        persist_job_state(job)
    if job.artifact_committed:
        return artifact_response(job_record(job))
    path = Path(job.result_path)
    if not path.exists():
        raise HTTPException(status_code=410, detail="result file missing on disk")

    if job.owner_id is not None:
        # Copy while holding the job lock. FileResponse reads later, after a
        # concurrent DELETE could already have removed the local file.
        try:
            with path.open("rb") as stream:
                data = stream.read(MAX_BYTES + 1)
        except OSError:
            raise ArtifactMissing() from None
        if len(data) > MAX_BYTES:
            raise HTTPException(status_code=413, detail="结果附件超过 20 MiB 下载限制，请减少批次规模后重新分析。")
        return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="result-{job.id}.xlsx"',
                                 "Cache-Control": "private, no-store"})

    return FileResponse(
        path=str(path),
        filename=path.name,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def read_stored_artifact(record: dict) -> bytes:
    with job_action_lock(record["id"]):
        ensure_not_deleting(record)
        return read_stored_artifact_locked(record)


def read_stored_artifact_locked(record: dict) -> bytes:
    live = registry.get(record["id"])
    if live is not None and live.owner_id != record["user_id"]:
        raise HTTPException(status_code=404, detail="job not found")
    # Download reconciliation and worker/GET saves share the same per-job lock;
    # an old missing-object observation must not overwrite a repaired upload.
    with live.persistence_lock if live else nullcontext():
        if live:
            record.update(job_record(live))
        ensure_not_deleting(record)
        return _read_stored_artifact(record, live)


def _read_stored_artifact(record: dict, live: JobState | None) -> bytes:
    metadata = record.get("artifact")
    if not metadata:
        raise ArtifactMissing()
    try:
        data = get_artifact_storage().download(metadata, record["user_id"], record["id"])
    except ArtifactMissing as exc:
        record.update(artifact_status="missing", artifact_error=str(exc))
        if live:
            live.artifact_status, live.artifact_error, live.artifact_committed = "missing", str(exc), False
        try:
            get_store().update_artifact(record["id"], record["user_id"], metadata, "missing", str(exc))
        except StoreUnavailable:
            if live:
                live.history_saved = False
            raise
        raise
    if record.get("artifact_status") != "stored":
        get_store().update_artifact(record["id"], record["user_id"], metadata, "stored")
        record.update(artifact_status="stored", artifact_error=None)
        if live:
            live.artifact_status, live.artifact_error, live.artifact_committed = "stored", None, True
    return data


def artifact_response(record: dict) -> Response:
    data = read_stored_artifact(record)
    metadata = record["artifact"]
    return Response(data, media_type=metadata["content_type"], headers={
        "Content-Disposition": f'attachment; filename="{metadata["filename"]}"',
        "Cache-Control": "private, no-store",
    })


@app.post("/jobs/{job_id}/cancel", status_code=202)
def cancel_job(job_id: str, principal: Principal = Depends(require_user)) -> dict:
    """Terminate a running job and free the single job slot.

    202, not 200: the runner only sets a flag here. The pump thread kills the
    worker, publishes the terminal `cancelled` status and releases the slot,
    so the outcome arrives over SSE and via GET /jobs/{id}."""
    job = owned_job(job_id, principal)
    try:
        registry.cancel(job)
    except JobNotCancellable as exc:
        raise HTTPException(status_code=409, detail=exc.reason)
    return {"job_id": job.id, "cancel_requested": True}
