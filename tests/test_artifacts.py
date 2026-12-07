"""Durability claims require both object bytes and owner-bound DB metadata."""

from copy import deepcopy
from io import BytesIO
import hashlib
import json
from zipfile import ZipFile

import pytest
import requests

from api import artifact_storage as storage, main, runner
from api.workbench_store import StoreUnavailable, SupabaseWorkbenchStore
from tests.test_workbench import ALICE, BOB, headers, job, setup  # noqa: F401


def xlsx():
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", "<workbook/>")
    return output.getvalue()


class MemoryArtifacts:
    def __init__(self):
        self.objects = {}
        self.calls = []
        self.fail = False

    def upload(self, metadata, data, owner, job_id):
        storage.validate_metadata(metadata, owner, job_id)
        self.calls.append(("upload", metadata["key"]))
        if self.fail:
            raise storage.ArtifactUnavailable()
        self.objects[metadata["key"]] = data

    def download(self, metadata, owner, job_id):
        storage.validate_metadata(metadata, owner, job_id)
        self.calls.append(("download", metadata["key"]))
        if self.fail:
            raise storage.ArtifactUnavailable()
        if metadata["key"] not in self.objects:
            raise storage.ArtifactMissing()
        return self.objects[metadata["key"]]


@pytest.fixture
def artifacts(setup, monkeypatch, tmp_path):  # noqa: F811 - imported pytest fixture
    client, memory = setup
    remote = MemoryArtifacts()
    monkeypatch.setattr(runner, "get_artifact_storage", lambda: remote)
    monkeypatch.setattr(main, "get_artifact_storage", lambda: remote)
    task = job()
    task.store = memory
    path = tmp_path / "result.xlsx"
    path.write_bytes(xlsx())
    task.result_path = str(path)
    memory.create_job(runner.job_record(task))
    runner.registry._jobs[task.id] = task
    return client, memory, remote, task, path


def test_stored_result_survives_registry_and_local_file_loss_without_public_metadata(artifacts):
    client, memory, remote, task, path = artifacts
    runner.persist_job_state(task)
    assert task.artifact_committed and memory.jobs[task.id]["artifact_status"] == "stored"
    expected = path.read_bytes()
    path.unlink()
    runner.registry.reset_for_tests()
    response = client.get(f"/jobs/{task.id}", headers=headers())
    summary = response.json()
    assert summary["artifact_durable"] and summary["download_available"]
    assert summary["history_length"] == 0 and summary["result_path"] is None
    assert "key" not in summary["artifact"] and "bucket" not in summary["artifact"]
    assert task.artifact["key"] not in json.dumps(summary)
    result = client.get(f"/jobs/{task.id}/result", headers=headers())
    assert result.status_code == 200 and result.content == expected
    assert result.headers["cache-control"] == "private, no-store"
    calls = len(remote.calls)
    for suffix in ("", "/result"):
        assert client.get(f"/jobs/{task.id}{suffix}", headers=headers("bob")).status_code == 404
    assert len(remote.calls) == calls
    assert client.get(f"/jobs/{task.id}/result").status_code == 401


def test_upload_failure_keeps_local_download_but_never_claims_durable_and_get_retries(artifacts):
    client, memory, remote, task, path = artifacts
    remote.fail = True
    runner.persist_job_state(task)
    summary = runner.job_summary(task)
    assert summary["artifact_status"] == "failed" and not summary["artifact_durable"]
    assert summary["download_available"] and summary["history_saved"]
    assert client.get(f"/jobs/{task.id}/result", headers=headers()).content == path.read_bytes()
    remote.fail = False
    updated = client.get(f"/jobs/{task.id}", headers=headers()).json()
    assert updated["artifact_durable"] and updated["artifact_status"] == "stored"


def test_pending_metadata_recovers_upload_after_final_db_commit_failed_and_restart(artifacts, monkeypatch):
    client, memory, remote, task, path = artifacts
    original = memory.update_job

    def fail_final(job_id, user_id, record):
        if record["artifact_status"] == "stored":
            raise StoreUnavailable()
        original(job_id, user_id, record)

    monkeypatch.setattr(memory, "update_job", fail_final)
    runner.persist_job_state(task)
    assert memory.jobs[task.id]["artifact_status"] == "pending"
    assert task.artifact["key"] in remote.objects
    assert not runner.job_summary(task)["artifact_durable"] and not task.history_saved
    path.unlink()
    runner.registry.reset_for_tests()
    recovered = client.get(f"/jobs/{task.id}", headers=headers()).json()
    assert recovered["artifact_status"] == "stored" and recovered["artifact_durable"]
    assert client.get(f"/jobs/{task.id}/result", headers=headers()).status_code == 200


def test_candidate_must_be_recorded_before_upload_and_retry_does_not_create_orphan(artifacts):
    _, memory, remote, task, _ = artifacts
    memory.fail = True
    runner.persist_job_state(task)
    assert not remote.calls and not task.history_saved and not task.artifact_committed
    memory.fail = False
    runner.persist_job_state(task)
    assert len(remote.objects) == 1 and task.artifact_committed


def test_missing_remote_updates_live_and_db_then_get_repairs_from_local_file(artifacts):
    client, memory, remote, task, _ = artifacts
    runner.persist_job_state(task)
    remote.objects.clear()
    assert client.get(f"/jobs/{task.id}/result", headers=headers()).status_code == 410
    assert task.artifact_status == "missing" and not task.artifact_committed
    assert memory.jobs[task.id]["artifact_status"] == "missing"
    listing = client.get("/me/jobs", headers=headers()).json()["items"][0]
    assert listing["artifact_status"] == "missing" and not listing["artifact_durable"]
    assert listing["download_available"]  # still a real local file
    assert client.get(f"/jobs/{task.id}", headers=headers()).json()["artifact_durable"]


def test_storage_outage_is_503_and_does_not_mark_a_stored_file_missing(artifacts):
    client, memory, remote, task, path = artifacts
    runner.persist_job_state(task)
    remote.fail = True
    path.unlink()
    runner.registry.reset_for_tests()
    assert client.get(f"/jobs/{task.id}/result", headers=headers()).status_code == 503
    assert memory.jobs[task.id]["artifact_status"] == "stored"
    remote.fail = False
    assert client.get(f"/jobs/{task.id}/result", headers=headers()).status_code == 200


def test_historical_missing_object_is_410_and_pending_recovery_never_invents_bytes(artifacts):
    client, memory, remote, task, path = artifacts
    remote.fail = True
    runner.persist_job_state(task)
    assert memory.jobs[task.id]["artifact_status"] == "failed"
    remote.fail = False
    path.unlink()
    runner.registry.reset_for_tests()
    summary = client.get(f"/jobs/{task.id}", headers=headers()).json()
    assert summary["artifact_status"] == "missing" and not summary["download_available"]
    assert client.get(f"/jobs/{task.id}/result", headers=headers()).status_code == 410


def test_metadata_cannot_redirect_storage_to_another_owner_or_job(artifacts):
    client, memory, remote, task, _ = artifacts
    runner.persist_job_state(task)
    runner.registry.reset_for_tests()
    memory.jobs[task.id]["artifact"]["key"] = task.artifact["key"].replace(ALICE, BOB)
    calls = len(remote.calls)
    assert client.get(f"/jobs/{task.id}", headers=headers()).status_code == 503
    assert client.get(f"/jobs/{task.id}/result", headers=headers()).status_code == 503
    assert len(remote.calls) == calls


def test_upload_rejects_invalid_xlsx_and_size_before_storage(artifacts, monkeypatch):
    _, _, remote, task, path = artifacts
    path.write_bytes(b"not an xlsx")
    runner.persist_job_state(task)
    assert task.artifact_status == "failed" and not remote.calls
    path.write_bytes(xlsx())
    monkeypatch.setattr(storage, "MAX_BYTES", 4)
    runner.persist_job_state(task)
    assert task.artifact_status == "failed" and not remote.calls


class Reply:
    def __init__(self, status=200, data=b"", body=None):
        self.status_code, self.data, self.body = status, data, body
        self.closed = False

    def json(self):
        return self.body

    def iter_content(self, chunk_size):
        yield self.data

    def close(self):
        self.closed = True


@pytest.mark.parametrize("response,error", [
    (Reply(404, body={"code": "NoSuchKey"}), storage.ArtifactMissing),
    (Reply(400, body={"statusCode": "404", "message": "Object not found"}), storage.ArtifactMissing),
    (Reply(404, body={"code": "NoSuchBucket"}), storage.ArtifactUnavailable),
    (Reply(403, body={"code": "AccessDenied"}), storage.ArtifactUnavailable),
    (Reply(503, body={}), storage.ArtifactUnavailable),
    (Reply(200, data=b"wrong hash"), storage.ArtifactUnavailable),
    (Reply(200, data=b"a" * 1000), storage.ArtifactUnavailable),
])
def test_storage_classifies_errors_and_checks_size_hash_without_reflecting_upstream(
    response, error, monkeypatch, tmp_path,
):
    path = tmp_path / "a.xlsx"
    path.write_bytes(xlsx())
    task = job()
    metadata, _ = storage.prepare_file(str(path), ALICE, task.id)
    monkeypatch.setattr(storage, "http_request", lambda *_, **__: response)
    with pytest.raises(error) as caught:
        storage.SupabaseArtifactStorage("https://example.test", "secret-value").download(metadata, ALICE, task.id)
    assert response.closed and "secret-value" not in str(caught.value)


def test_immutable_duplicate_upload_is_verified_and_never_sends_secret_key_as_jwt(monkeypatch, tmp_path):
    path = tmp_path / "a.xlsx"
    path.write_bytes(xlsx())
    task = job()
    metadata, data = storage.prepare_file(str(path), ALICE, task.id)
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return Reply(409, body={"code": "Duplicate"}) if method == "POST" else Reply(data=data)

    monkeypatch.setattr(storage, "http_request", request)
    storage.SupabaseArtifactStorage("https://example.test", "sb_secret_fixture").upload(metadata, data, ALICE, task.id)
    assert [item[0] for item in calls] == ["POST", "GET"]
    assert calls[0][2]["headers"]["x-upsert"] == "false"
    assert all("Authorization" not in item[2]["headers"] for item in calls)
    assert all(item[2]["allow_redirects"] is False for item in calls)
    assert metadata["sha256"] == hashlib.sha256(data).hexdigest()


def test_storage_transport_failure_is_not_missing(monkeypatch, tmp_path):
    path = tmp_path / "a.xlsx"
    path.write_bytes(xlsx())
    task = job()
    metadata, _ = storage.prepare_file(str(path), ALICE, task.id)

    def unavailable(*_, **__):
        raise requests.Timeout("must not reflect sensitive headers")

    monkeypatch.setattr(storage, "http_request", unavailable)
    with pytest.raises(storage.ArtifactUnavailable):
        storage.SupabaseArtifactStorage("https://example.test", "fixture").download(metadata, ALICE, task.id)


def test_recovery_write_filters_owner_terminal_job_and_exact_immutable_candidate(monkeypatch):
    calls = []
    store = SupabaseWorkbenchStore("https://example.test", "fixture")
    monkeypatch.setattr(store, "_request", lambda *args, **kwargs: calls.append((args, kwargs)) or Reply(body=[{}]))
    store.update_artifact("a" * 32, ALICE, {"key": "exact-object"}, "stored")
    assert calls[0][1]["params"] == {
        "id": "eq." + "a" * 32, "user_id": "eq." + ALICE, "status": "eq.done",
        "artifact->>key": "eq.exact-object",
        "deletion_pending": "eq.false",
    }


def test_history_preserves_name_snapshot_and_only_fills_missing_names(artifacts, monkeypatch):
    client, memory, _, task, _ = artifacts
    record = deepcopy(memory.jobs[task.id])
    record["spec"]["company_codes"] = ["600519", "000001"]
    record["spec"]["company_names"] = {"600519": "任务时名称"}
    memory.jobs[task.id] = record
    runner.registry.reset_for_tests()
    monkeypatch.setattr(main.stock_catalog, "names", lambda codes: {code: "当前目录名称" for code in codes})
    summary = client.get(f"/jobs/{task.id}", headers=headers()).json()
    assert summary["spec"]["company_names"] == {"600519": "任务时名称", "000001": "当前目录名称"}
