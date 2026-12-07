"""Persistence boundaries: ownership, restart semantics and failure honesty."""

import asyncio
import threading
import time
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest
import requests
import httpx
from fastapi import Header, HTTPException
from fastapi.testclient import TestClient

from api import main, runner, workbench_store
from api.auth import Principal, require_user
from api.progress import apply_report, initial_progress
from api.workbench_store import StoreUnavailable, SupabaseWorkbenchStore


ALICE, BOB = str(uuid4()), str(uuid4())
STOCK = {"code": "600519", "name": "贵州茅台", "market": "SH", "pinyin": "gzmt", "supported": True}


class MemoryStore:
    """External store survives a fresh runner registry, just like Postgres."""
    def __init__(self):
        self.jobs = {}
        self.watchlist = {}
        self.fail = False

    def check(self):
        if self.fail:
            raise StoreUnavailable()

    def create_job(self, record):
        self.check()
        self.jobs[record["id"]] = deepcopy(record)

    def update_job(self, job_id, user_id, record):
        self.check()
        assert self.jobs[job_id]["user_id"] == user_id
        if self.jobs[job_id].get("deletion_pending"):
            raise StoreUnavailable()
        self.jobs[job_id] = deepcopy(record)

    def get_job(self, job_id, user_id):
        self.check()
        row = self.jobs.get(job_id)
        return deepcopy(row) if row and row["user_id"] == user_id else None

    def update_artifact(self, job_id, user_id, artifact, state, error=None):
        self.check()
        row = self.jobs[job_id]
        assert row["user_id"] == user_id and row["artifact"]["key"] == artifact["key"]
        if row.get("deletion_pending"):
            raise StoreUnavailable()
        row.update(artifact_status=state, artifact_error=error)

    def begin_delete(self, job_id, user_id):
        self.check()
        row = self.jobs[job_id]
        assert row["user_id"] == user_id and row["status"] not in {"pending", "running"}
        row["deletion_pending"] = True
        return deepcopy(row)

    def delete_job(self, job_id, user_id):
        self.check()
        row = self.jobs[job_id]
        assert row["user_id"] == user_id and row["deletion_pending"]
        del self.jobs[job_id]

    def list_jobs(self, user_id, limit, offset):
        self.check()
        rows = [deepcopy(row) for row in self.jobs.values() if row["user_id"] == user_id]
        return rows[offset:offset + limit], len(rows)

    def list_watchlist(self, user_id):
        self.check()
        return [deepcopy(row) for (owner, _), row in self.watchlist.items() if owner == user_id]

    def put_watchlist(self, user_id, stock):
        self.check()
        self.watchlist[user_id, stock["code"]] = deepcopy(stock)
        return stock

    def delete_watchlist(self, user_id, code):
        self.check()
        self.watchlist.pop((user_id, code), None)


@pytest.fixture
def setup(monkeypatch):
    memory = MemoryStore()

    def user(authorization: str | None = Header(None)):
        user_id = {"Bearer alice": ALICE, "Bearer bob": BOB}.get(authorization)
        if not user_id:
            raise HTTPException(status_code=401)
        return Principal(user_id=user_id)

    main.app.dependency_overrides[require_user] = user
    monkeypatch.setattr(main, "get_store", lambda: memory)
    monkeypatch.setattr(runner, "get_store", lambda: memory)
    monkeypatch.setattr(main.stock_catalog, "search", lambda *_: {"items": [STOCK]})
    monkeypatch.setenv("JOB_RUNNER_MODE", "process")
    runner.registry.reset_for_tests()
    with TestClient(main.app) as client:
        yield client, memory
    main.app.dependency_overrides.clear()
    runner.registry.reset_for_tests()


def headers(who="alice"):
    return {"Authorization": f"Bearer {who}"}


def job(owner=ALICE, status="done"):
    return runner.JobState(id=uuid4().hex, spec=runner.JobSpec(["600519"], [2023]),
                           owner_id=owner, status=status)


def test_history_survives_registry_restart_and_does_not_offer_expired_file(setup, tmp_path):
    client, memory = setup
    finished = job()
    output = tmp_path / "result.xlsx"
    output.write_bytes(b"test")
    finished.result_path = str(output)
    memory.create_job(runner.job_record(finished))
    runner.registry._jobs[finished.id] = finished
    assert client.get("/me/jobs", headers=headers()).json()["items"][0]["download_available"] is True
    runner.registry.reset_for_tests()
    snapshot = client.get(f"/jobs/{finished.id}", headers=headers()).json()
    assert snapshot["status"] == "done"
    assert snapshot["download_available"] is False
    assert snapshot["history_syncing"] is False
    assert snapshot["result_path"] is None
    assert client.get(f"/jobs/{finished.id}/result", headers=headers()).status_code == 410
    assert client.get("/me/jobs", headers=headers()).json()["total"] == 1


def test_restarted_interrupted_task_keeps_real_completed_report_counts(setup):
    client, memory = setup
    old = job(status="interrupted")
    old.progress = apply_report(old.progress, {
        "code": "600519", "year": 2023, "report_type": "annual", "status": "running", "stage": "parsing",
    })
    memory.create_job(runner.job_record(old))
    result = client.get(f"/jobs/{old.id}", headers=headers()).json()
    assert result["status"] == "interrupted"
    assert result["progress"]["done"] == 0
    assert result["progress"]["items"][0]["stage"] == "interrupted"


def test_history_and_watchlist_are_isolated_from_other_accounts(setup):
    client, memory = setup
    private_job = job(owner=BOB)
    memory.create_job(runner.job_record(private_job))
    assert client.get("/me/jobs", headers=headers()).json() == {"items": [], "total": 0}
    for suffix in ("", "/result", "/stream"):
        assert client.get(f"/jobs/{private_job.id}{suffix}", headers=headers()).status_code == 404
    assert client.post(f"/jobs/{private_job.id}/cancel", headers=headers()).status_code == 404
    assert client.put("/me/watchlist/600519", headers=headers("bob")).status_code == 200
    assert client.get("/me/watchlist", headers=headers()).json() == {"items": []}
    client.delete("/me/watchlist/600519", headers=headers())
    assert len(client.get("/me/watchlist", headers=headers("bob")).json()["items"]) == 1


def test_watchlist_uses_verified_owner_and_catalogue_not_supplied_identity(setup):
    client, memory = setup
    result = client.put("/me/watchlist/600519", headers=headers(),
                        json={"user_id": BOB, "name": "forged", "supported": False})
    assert result.status_code == 200 and result.json()["name"] == STOCK["name"]
    assert (ALICE, "600519") in memory.watchlist
    assert client.put("/me/watchlist/123456", headers=headers()).status_code == 404
    assert client.put("/me/watchlist/bad", headers=headers()).status_code == 422
    assert client.delete("/me/watchlist/600519", headers=headers()).status_code == 204


@pytest.mark.parametrize("path", ["/me/jobs", "/me/watchlist"])
def test_account_endpoints_require_session_and_db_errors_are_not_empty_success(setup, path):
    client, memory = setup
    assert client.get(path).status_code == 401
    memory.fail = True
    assert client.get(path, headers=headers()).status_code == 503


def test_create_persists_verified_owner_before_starting_worker(setup, monkeypatch):
    client, memory = setup

    def launch(created, _loop):
        assert memory.jobs[created.id]["user_id"] == ALICE
        assert memory.jobs[created.id]["status"] == "pending"
        return created

    monkeypatch.setattr(runner, "start_job_process", launch)
    response = client.post("/jobs", headers=headers(), json={
        "company_codes": ["600519"], "years": [2023], "owner_id": BOB, "status": "done",
    })
    assert response.status_code == 200
    assert memory.jobs[response.json()["job_id"]]["status"] == "pending"


def test_create_db_failure_does_not_start_worker_or_occupy_single_slot(setup, monkeypatch):
    client, memory = setup
    memory.fail = True
    launched = []
    monkeypatch.setattr(runner, "start_job_process", lambda *args: launched.append(args))
    response = client.post("/jobs", headers=headers(), json={"company_codes": ["600519"], "years": [2023]})
    assert response.status_code == 503
    assert launched == [] and runner.registry.running_id() is None


def test_terminal_persistence_failure_is_visible_and_later_write_retries():
    memory = MemoryStore()
    finished = job(status="running")
    finished.store = memory
    memory.create_job(runner.job_record(finished))
    memory.fail = True
    loop = asyncio.new_event_loop()
    loop.close()
    finished.status = "done"
    runner._enqueue(loop, finished, {"type": "done", "rows": 1})
    assert finished.history_saved is False
    assert finished.history[-1]["history_saved"] is False
    assert finished.history[-1]["history_syncing"] is False
    assert memory.jobs[finished.id]["status"] == "running"
    memory.fail = False
    runner._enqueue(loop, finished, {"type": "eof"})
    assert finished.history_saved is True and memory.jobs[finished.id]["status"] == "done"


def test_eof_does_not_reopen_an_already_saved_terminal_state():
    finished = job(status="done")
    writes = []
    finished.store = SimpleNamespace(update_job=lambda *args: writes.append(args))
    loop = asyncio.new_event_loop()
    loop.close()
    runner._enqueue(loop, finished, {"type": "eof"})
    assert writes == []
    assert finished.history[-1]["history_saved"] is True
    assert finished.history[-1]["history_syncing"] is False


def test_reading_live_job_retries_a_failed_terminal_save(setup):
    client, memory = setup
    finished = job(status="running")
    memory.create_job(runner.job_record(finished))
    finished.store = memory
    finished.status = "done"
    finished.history_saved = False
    runner.registry._jobs[finished.id] = finished
    assert client.get(f"/jobs/{finished.id}", headers=headers()).json()["history_saved"] is True
    assert memory.jobs[finished.id]["status"] == "done"


def test_slow_save_cannot_overwrite_a_later_terminal_status():
    running = job(status="running")
    entered, release, later_entered = threading.Event(), threading.Event(), threading.Event()
    writes = []

    def update(_job_id, _owner, record):
        if not entered.is_set():
            entered.set()
            release.wait(2)
        else:
            later_entered.set()
        writes.append(record["status"])

    running.store = SimpleNamespace(update_job=update)
    first = threading.Thread(target=runner.persist_job_state, args=(running,))
    second = threading.Thread(target=runner.persist_job_state, args=(running,))
    first.start()
    assert entered.wait(1)
    running.status = "done"
    second.start()
    try:
        assert not later_entered.wait(0.05), "concurrent persistence writes can arrive out of order"
    finally:
        release.set()
        first.join(2)
        second.join(2)
    assert writes == ["running", "done"]


def test_slow_historical_stream_lookup_does_not_block_other_requests(setup, monkeypatch):
    _client, memory = setup
    started, release = threading.Event(), threading.Event()

    def slow_lookup(*_args):
        started.set()
        release.wait(2)
        return None

    monkeypatch.setattr(memory, "get_job", slow_lookup)

    async def exercise():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            began = time.monotonic()
            lookup = asyncio.create_task(client.get(f"/jobs/{uuid4().hex}/stream", headers=headers()))
            try:
                assert await asyncio.to_thread(started.wait, 1)
                health = await client.get("/healthz")
                assert health.status_code == 200
                assert time.monotonic() - began < 1, "database lookup blocked the event loop"
            finally:
                release.set()
            assert (await lookup).status_code == 404

    asyncio.run(exercise())


def test_progress_counts_actual_outcomes_without_faking_failed_reports_as_success():
    progress = initial_progress(runner.JobSpec(["600519"], [2022, 2023, 2024]))
    for year, status in [(2022, "done"), (2023, "error"), (2024, "skipped")]:
        progress = apply_report(progress, {"code": "600519", "year": year, "report_type": "annual",
                                           "status": status, "stage": "terminal"})
    assert (progress["done"], progress["total"], progress["succeeded"], progress["failed"]) == (3, 3, 1, 1)
    late = apply_report(progress, {"code": "600519", "year": 2022, "report_type": "annual",
                                   "status": "running", "stage": "parsing"})
    assert late == progress


def response(body=None, status=200, total=1):
    return SimpleNamespace(status_code=status, headers={"Content-Range": f"0-0/{total}"}, json=lambda: body)


def test_supabase_queries_filter_verified_owner_and_do_not_use_secret_key_as_jwt(monkeypatch):
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return response([{"id": "one"}])

    monkeypatch.setattr(workbench_store, "http_request", request)
    store = SupabaseWorkbenchStore("https://project.supabase.co", "sb_secret_test")
    store.list_jobs(ALICE, 10, 20)
    store.get_job("a" * 32, ALICE)
    store.delete_watchlist(ALICE, "600519")
    for _, _, options in calls:
        assert options["params"]["user_id"] == f"eq.{ALICE}"
        assert options["headers"]["apikey"] == "sb_secret_test"
        assert "Authorization" not in options["headers"]
        assert options["allow_redirects"] is False
    assert calls[0][2]["params"]["offset"] == 20
    assert calls[0][2]["headers"]["Prefer"] == "count=exact"


def test_restart_reconciliation_only_interrupts_prior_instance_active_records(monkeypatch):
    calls = []
    monkeypatch.setattr(workbench_store, "http_request", lambda *a, **kw: calls.append((a, kw)) or response(status=204))
    store = SupabaseWorkbenchStore("https://project.supabase.co", "server-jwt", "new-instance")
    store.reconcile_restart()
    args, options = calls[0]
    assert args[0] == "PATCH"
    assert options["params"] == {"instance_id": "neq.new-instance", "status": "in.(pending,running)",
                                 "deletion_pending": "eq.false"}
    assert options["json"]["status"] == "interrupted"
    assert "progress" not in options["json"]  # retain true completed outcomes


def test_partial_content_is_a_successful_history_page(monkeypatch):
    monkeypatch.setattr(workbench_store, "http_request",
                        lambda *a, **kw: response([{"id": "one"}], status=206, total=71))
    store = SupabaseWorkbenchStore("https://project.supabase.co", "server-jwt")
    items, total = store.list_jobs(ALICE, 1, 10)
    assert items == [{"id": "one"}] and total == 71


@pytest.mark.parametrize("kind", ["http", "network", "malformed", "missing_row"])
def test_supabase_failure_does_not_report_write_success_or_expose_secret(monkeypatch, kind):
    def request(*_args, **_kwargs):
        if kind == "network":
            raise requests.ConnectionError("server-jwt should not appear")
        return response(None if kind == "malformed" else [], 503 if kind == "http" else 200)

    monkeypatch.setattr(workbench_store, "http_request", request)
    store = SupabaseWorkbenchStore("https://project.supabase.co", "server-jwt")
    with pytest.raises(StoreUnavailable) as caught:
        store.update_job("a" * 32, ALICE, {"status": "done"})
    assert "server-jwt" not in str(caught.value)


def test_persistence_never_falls_back_to_browser_publishable_key(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://project.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "sb_publishable_wrong")
    with pytest.raises(StoreUnavailable):
        workbench_store.store_config()
