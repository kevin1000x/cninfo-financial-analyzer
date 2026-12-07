"""History actions are owner-bound and cannot revive deleted attachments."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import threading
from uuid import uuid4

import pytest

from api import artifact_storage as storage, main, runner
from api.workbench_store import StoreUnavailable, SupabaseWorkbenchStore
from tests.test_artifacts import MemoryArtifacts, Reply, xlsx
from tests.test_workbench import ALICE, BOB, headers, job, setup  # noqa: F401


class ActionArtifacts(MemoryArtifacts):
    def delete(self, metadata, owner, job_id):
        storage.validate_metadata(metadata, owner, job_id)
        self.calls.append(("delete", metadata["key"]))
        if self.fail:
            raise storage.ArtifactUnavailable()
        self.objects.pop(metadata["key"], None)


@pytest.fixture
def history(setup, monkeypatch, tmp_path):  # noqa: F811 - imported pytest fixture
    client, memory = setup
    monkeypatch.chdir(tmp_path)
    remote = ActionArtifacts()
    monkeypatch.setattr(runner, "get_artifact_storage", lambda: remote)
    monkeypatch.setattr(main, "get_artifact_storage", lambda: remote)
    monkeypatch.setattr(runner, "start_job_process", lambda task, loop: task)
    source = job()
    source.store = memory
    directory = Path("data/results/jobs") / source.id
    directory.mkdir(parents=True)
    path = directory / "result.xlsx"
    path.write_bytes(xlsx())
    source.result_path = str(path)
    memory.create_job(runner.job_record(source))
    runner.registry._jobs[source.id] = source
    runner.persist_job_state(source)
    return client, memory, remote, source, path


def test_rerun_new_identity_preserves_parameters_and_source_ignores_request_body(history, monkeypatch):
    client, memory, _, source, _ = history
    source.spec.years = [2021, 2023]
    source.spec.report_types = ["semi_annual"]
    source.spec.financial_data_source = "akshare"
    source.spec.delete_pdf = False
    source.spec.save_parsed_text = False
    memory.update_job(source.id, ALICE, runner.job_record(source))
    original = deepcopy(memory.jobs[source.id])
    monkeypatch.setattr(main.stock_catalog, "names", lambda codes: {"600519": "当前目录名称"})
    response = client.post(f"/jobs/{source.id}/rerun", headers=headers(),
                           json={"user_id": BOB, "company_codes": ["000001"], "years": [2010]})
    assert response.status_code == 200
    new_id = response.json()["job_id"]
    assert new_id != source.id
    created = memory.jobs[new_id]
    assert created["user_id"] == ALICE and created["status"] == "pending"
    assert created["spec"] == {**original["spec"], "company_names": {"600519": "当前目录名称"}}
    assert memory.jobs[source.id] == original


def test_rerun_preserves_approved_relative_csv_without_exposing_absolute_paths(history):
    client, memory, _, source, _ = history
    csv = Path("examples/financial_data.csv")
    csv.parent.mkdir()
    csv.write_text("stock_code,year,ROA\n600519,2023,0.1\n")
    source.spec.financial_data_csv = str(csv.resolve())
    memory.update_job(source.id, ALICE, runner.job_record(source))
    assert memory.jobs[source.id]["spec"]["financial_data_csv"] == "examples/financial_data.csv"
    response = client.post(f"/jobs/{source.id}/rerun", headers=headers())
    assert response.status_code == 200
    task = runner.registry.get(response.json()["job_id"])
    assert task.spec.financial_data_csv == str(csv.resolve())
    assert memory.jobs[task.id]["spec"]["financial_data_csv"] == "examples/financial_data.csv"


@pytest.mark.parametrize("kind", ["old", "custom_csv", "missing_csv", "invalid_year"])
def test_rerun_never_silently_changes_incomplete_or_unavailable_financial_inputs(history, kind):
    client, memory, _, source, _ = history
    if kind == "custom_csv":
        source.spec.financial_data_csv = "/private/unavailable/custom.csv"
        memory.update_job(source.id, ALICE, runner.job_record(source))
        assert "/private" not in str(memory.jobs[source.id]["spec"])
    elif kind == "old":
        memory.jobs[source.id]["spec"].pop("rerun_spec_version")
    elif kind == "missing_csv":
        memory.jobs[source.id]["spec"]["financial_data_csv"] = "examples/financial_data.csv"
    else:
        memory.jobs[source.id]["spec"]["years"] = [1000]
    runner.registry.reset_for_tests()
    if kind in {"old", "custom_csv"}:
        summary = client.get(f"/jobs/{source.id}", headers=headers()).json()
        assert not summary["can_rerun"] and summary["rerun_unavailable_reason"]
    assert client.post(f"/jobs/{source.id}/rerun", headers=headers()).status_code == 409
    assert len(memory.jobs) == 1


@pytest.mark.parametrize("operation", ["delete", "rerun"])
@pytest.mark.parametrize("state", ["pending", "running", "worker_tail"])
def test_active_source_refused_until_worker_releases_slot(history, operation, state):
    client, memory, remote, source, path = history
    if state == "worker_tail":
        runner.registry._running_id = source.id
    else:
        source.status = state
        memory.jobs[source.id]["status"] = state
    calls = len(remote.calls)
    response = client.delete(f"/jobs/{source.id}", headers=headers()) if operation == "delete" else client.post(
        f"/jobs/{source.id}/rerun", headers=headers())
    assert response.status_code == 409 and path.exists()
    assert len(remote.calls) == calls and not memory.jobs[source.id]["deletion_pending"]


def test_rerun_preserves_global_busy_limit_without_disclosing_foreign_active_id(history):
    client, memory, _, source, _ = history
    other = runner.registry.reserve(runner.JobSpec(["000001"], [2023]), owner_id=BOB)
    response = client.post(f"/jobs/{source.id}/rerun", headers=headers())
    assert response.status_code == 429 and other.id not in response.text
    assert len(memory.jobs) == 1


def test_other_history_rerun_cannot_overwrite_a_terminal_worker_slot_before_release(history):
    client, memory, _, source, _ = history
    closing = runner.registry.reserve(runner.JobSpec(["000001"], [2023]), owner_id=ALICE)
    closing.status = "done"
    memory.create_job(runner.job_record(closing))
    response = client.post(f"/jobs/{source.id}/rerun", headers=headers())
    assert response.status_code == 429 and response.json()["detail"]["running_job_id"] == closing.id
    assert runner.registry.running_id() == closing.id and len(memory.jobs) == 2
    assert client.delete(f"/jobs/{closing.id}", headers=headers()).status_code == 409
    runner.registry.release(closing.id)
    assert client.post(f"/jobs/{source.id}/rerun", headers=headers()).status_code == 200


@pytest.mark.parametrize("method,suffix", [("DELETE", ""), ("POST", "/rerun")])
def test_foreign_unknown_and_anonymous_actions_never_touch_storage(history, method, suffix):
    client, memory, remote, source, _ = history
    calls = len(remote.calls)
    assert client.request(method, f"/jobs/{source.id}{suffix}", headers=headers("bob")).status_code == 404
    assert client.request(method, f"/jobs/{uuid4().hex}{suffix}", headers=headers()).status_code == 404
    assert client.request(method, f"/jobs/{source.id}{suffix}").status_code == 401
    assert len(remote.calls) == calls and len(memory.jobs) == 1


def test_delete_orders_marker_object_local_row_then_discards_registry_and_freezes_old_references(history, monkeypatch):
    client, memory, remote, source, path = history
    sibling = path.parent.parent / uuid4().hex / "keep.xlsx"
    sibling.parent.mkdir()
    sibling.write_bytes(b"unrelated")
    original_remove = remote.delete
    original_delete = memory.delete_job
    order = []

    def remove(*args):
        assert memory.jobs[source.id]["deletion_pending"]
        assert source.id in memory.jobs and path.exists()
        order.append("object")
        original_remove(*args)

    def delete_row(*args):
        assert not remote.objects and not path.exists()
        order.append("row")
        original_delete(*args)

    monkeypatch.setattr(remote, "delete", remove)
    monkeypatch.setattr(memory, "delete_job", delete_row)
    assert client.delete(f"/jobs/{source.id}", headers=headers()).status_code == 204
    assert order == ["object", "row"] and sibling.read_bytes() == b"unrelated"
    assert source.id not in memory.jobs and runner.registry.get(source.id) is None
    assert client.get(f"/jobs/{source.id}", headers=headers()).status_code == 404
    calls, events = len(remote.calls), len(source.history)
    subscriber = asyncio.Queue()
    source.subscribers.append(subscriber)
    runner.persist_job_state(source)
    loop = asyncio.new_event_loop()
    try:
        runner._enqueue(loop, source, {"type": "done", "rows": 1})
        loop.run_until_complete(runner._publish(source, {"type": "eof"}))
    finally:
        loop.close()
    assert len(remote.calls) == calls and len(source.history) == events
    assert not memory.jobs and not remote.objects
    assert subscriber.get_nowait()["type"] == "eof" and subscriber.empty()


def test_storage_failure_exposes_retryable_tombstone_and_disables_all_reads_and_rerun(history):
    client, memory, remote, source, path = history
    remote.fail = True
    assert client.delete(f"/jobs/{source.id}", headers=headers()).status_code == 503
    assert memory.jobs[source.id]["deletion_pending"] and path.exists()
    summary = client.get(f"/jobs/{source.id}", headers=headers()).json()
    listed = client.get("/me/jobs", headers=headers()).json()["items"][0]
    for row in (summary, listed):
        assert row["deletion_pending"] and not row["download_available"] and not row["can_rerun"]
    for suffix in ("/result", "/stream"):
        assert client.get(f"/jobs/{source.id}{suffix}", headers=headers()).status_code == 409
    assert client.post(f"/jobs/{source.id}/rerun", headers=headers()).status_code == 409
    remote.fail = False
    assert client.delete(f"/jobs/{source.id}", headers=headers()).status_code == 204


def test_failed_marker_does_not_delete_object_and_live_pending_does_not_prevent_retry(history, monkeypatch):
    client, memory, remote, source, path = history
    original = memory.begin_delete
    monkeypatch.setattr(memory, "begin_delete", lambda *_: (_ for _ in ()).throw(StoreUnavailable()))
    calls = len(remote.calls)
    assert client.delete(f"/jobs/{source.id}", headers=headers()).status_code == 503
    assert len(remote.calls) == calls and path.exists()
    assert not memory.jobs[source.id]["deletion_pending"]
    assert client.get("/me/jobs", headers=headers()).json()["items"][0]["deletion_pending"]
    monkeypatch.setattr(memory, "begin_delete", original)
    assert client.delete(f"/jobs/{source.id}", headers=headers()).status_code == 204


def test_row_delete_failure_survives_restart_and_retry_does_not_recreate_attachment(history, monkeypatch):
    client, memory, remote, source, path = history
    original = memory.delete_job
    monkeypatch.setattr(memory, "delete_job", lambda *_: (_ for _ in ()).throw(StoreUnavailable()))
    assert client.delete(f"/jobs/{source.id}", headers=headers()).status_code == 503
    assert memory.jobs[source.id]["deletion_pending"] and not remote.objects and not path.exists()
    runner.registry.reset_for_tests()
    calls = len(remote.calls)
    assert client.get(f"/jobs/{source.id}", headers=headers()).json()["deletion_pending"]
    assert len(remote.calls) == calls
    monkeypatch.setattr(memory, "delete_job", original)
    assert client.delete(f"/jobs/{source.id}", headers=headers()).status_code == 204
    assert not memory.jobs and not remote.objects


def test_delete_without_artifact_still_removes_only_own_job_local_outputs(history):
    client, memory, remote, source, path = history
    source.artifact = None
    source.artifact_status = "none"
    source.artifact_committed = False
    memory.jobs[source.id] = runner.job_record(source)
    calls = len(remote.calls)
    assert client.delete(f"/jobs/{source.id}", headers=headers()).status_code == 204
    assert len(remote.calls) == calls and not path.exists()


def test_delete_refuses_tampered_remote_key_and_local_symlink_without_deleting_other_files(history):
    client, memory, remote, source, path = history
    original_key = source.artifact["key"]
    memory.jobs[source.id]["artifact"]["key"] = original_key.replace(ALICE, BOB)
    calls = len(remote.calls)
    assert client.delete(f"/jobs/{source.id}", headers=headers()).status_code == 503
    assert len(remote.calls) == calls and path.exists()
    memory.jobs[source.id]["artifact"]["key"] = original_key
    path.unlink()
    path.parent.rmdir()
    other = Path("unrelated")
    other.mkdir()
    (other / "keep").write_text("keep")
    path.parent.symlink_to(other.resolve(), target_is_directory=True)
    assert client.delete(f"/jobs/{source.id}", headers=headers()).status_code == 503
    assert (other / "keep").read_text() == "keep" and memory.jobs[source.id]["deletion_pending"]


def test_download_started_before_delete_finishes_with_bytes_then_delete_can_complete(history, monkeypatch):
    client, memory, remote, source, _ = history
    runner.registry.reset_for_tests()  # also cover the historical lock path
    entered, release = threading.Event(), threading.Event()
    original = remote.download

    def slow_download(*args):
        entered.set()
        assert release.wait(3)
        return original(*args)

    monkeypatch.setattr(remote, "download", slow_download)
    with ThreadPoolExecutor(max_workers=2) as pool:
        downloading = pool.submit(client.get, f"/jobs/{source.id}/result", headers=headers())
        assert entered.wait(2)
        deleting = pool.submit(client.delete, f"/jobs/{source.id}", headers=headers())
        assert not memory.jobs[source.id]["deletion_pending"]
        release.set()
        assert downloading.result(timeout=4).status_code == 200
        assert deleting.result(timeout=4).status_code == 204


@pytest.mark.parametrize("operation", ["download", "rerun"])
def test_delete_started_first_serializes_concurrent_download_and_rerun_to_404(history, monkeypatch, operation):
    client, _, remote, source, _ = history
    entered, release = threading.Event(), threading.Event()
    original = remote.delete

    def slow_delete(*args):
        entered.set()
        assert release.wait(3)
        original(*args)

    monkeypatch.setattr(remote, "delete", slow_delete)
    with ThreadPoolExecutor(max_workers=2) as pool:
        deleting = pool.submit(client.delete, f"/jobs/{source.id}", headers=headers())
        assert entered.wait(2)
        method, suffix = (client.get, "/result") if operation == "download" else (client.post, "/rerun")
        action = pool.submit(method, f"/jobs/{source.id}{suffix}", headers=headers())
        release.set()
        assert deleting.result(timeout=4).status_code == 204
        assert action.result(timeout=4).status_code == 404


def test_store_tombstone_filters_prevent_late_writes_and_bound_delete_to_owner(monkeypatch):
    calls = []
    store = SupabaseWorkbenchStore("https://example.test", "fixture")
    monkeypatch.setattr(store, "_request", lambda *args, **kwargs: calls.append((args, kwargs)) or Reply(body=[{}]))
    store.update_job("a" * 32, ALICE, {"deletion_pending": False})
    store.update_artifact("a" * 32, ALICE, {"key": "same"}, "stored")
    store.begin_delete("a" * 32, ALICE)
    store.delete_job("a" * 32, ALICE)
    for _, options in calls[:2]:
        assert options["params"]["deletion_pending"] == "eq.false"
    assert calls[2][1]["params"]["status"] == "not.in.(pending,running)"
    assert calls[3][1]["params"] == {"id": "eq." + "a" * 32,
                                     "user_id": "eq." + ALICE, "deletion_pending": "eq.true"}


def test_storage_delete_exact_key_and_requires_confirmed_absence(history, monkeypatch):
    _, _, _, source, _ = history
    calls = []

    def request(method, url, **options):
        calls.append((method, url, options))
        return Reply(200, body=[]) if method == "DELETE" else Reply(404, body={"code": "NoSuchKey"})

    monkeypatch.setattr(storage, "http_request", request)
    cloud = storage.SupabaseArtifactStorage("https://example.test", "sb_secret_fixture")
    cloud.delete(source.artifact, ALICE, source.id)
    assert calls[0][1] == "https://example.test/storage/v1/object/workbench-results"
    assert calls[0][2]["json"] == {"prefixes": [source.artifact["key"]]}
    assert [call[0] for call in calls] == ["DELETE", "GET"]
    monkeypatch.setattr(storage, "http_request", lambda *_, **__: Reply(200, data=xlsx(), body=[]))
    with pytest.raises(storage.ArtifactUnavailable):
        cloud.delete(source.artifact, ALICE, source.id)


def test_storage_delete_bypasses_stale_cached_bytes_with_a_new_nonce_each_time(history, monkeypatch):
    _, _, _, source, path = history
    calls = []
    data = path.read_bytes()

    def request(method, url, **options):
        calls.append((method, options))
        if method == "DELETE":
            return Reply(200, body=[])
        if options.get("params", {}).get("cacheNonce"):
            return Reply(400, body={"statusCode": "404", "message": "Object not found"})
        return Reply(200, data=data)  # The old URL remains cached after deletion.

    monkeypatch.setattr(storage, "http_request", request)
    cloud = storage.SupabaseArtifactStorage("https://example.test", "sb_secret_fixture")
    assert cloud.download(source.artifact, ALICE, source.id) == data
    cloud.delete(source.artifact, ALICE, source.id)
    cloud.delete(source.artifact, ALICE, source.id)
    assert cloud.download(source.artifact, ALICE, source.id) == data
    assert "params" not in calls[0][1] and "params" not in calls[-1][1]
    nonces = [options["params"]["cacheNonce"] for method, options in calls
              if method == "GET" and "params" in options]
    assert len(nonces) == len(set(nonces)) == 2
    assert all(len(nonce) == 32 and int(nonce, 16) > 0 for nonce in nonces)


def test_signed_local_fallback_has_a_bounded_memory_read(history, monkeypatch):
    client, _, remote, source, _ = history
    source.artifact_committed = False
    source.artifact_status = "failed"
    remote.fail = True
    monkeypatch.setattr(main, "MAX_BYTES", 4)
    assert client.get(f"/jobs/{source.id}/result", headers=headers()).status_code == 413
