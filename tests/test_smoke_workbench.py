"""Live QA acceptance must verify durable bytes and only delete its own fixtures."""

import io
import json
import stat
from types import SimpleNamespace
import zipfile

import pytest

from scripts import smoke_workbench as smoke


OWNER = "11111111-1111-4111-8111-111111111111"
FOREIGN = "22222222-2222-4222-8222-222222222222"
JOB = "a" * 32


def response(body=None, content=b""):
    return SimpleNamespace(json=lambda: body, content=content)


def workbook(text="example"):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in {"[Content_Types].xml": "<Types/>",
                           "xl/workbook.xml": f"<workbook>{text}</workbook>"}.items():
            archive.writestr(zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0)), data)
    return buffer.getvalue()


def fixture_smoke(tmp_path):
    item = smoke.Smoke.__new__(smoke.Smoke)
    path = tmp_path / ".env.qa-artifacts.json"
    path.write_text("{}")
    item.args = SimpleNamespace(accounts_file=path)
    item.base = "https://example.invalid"
    item.supabase = "https://project.supabase.co"
    item.public_key = "public-test-key"
    item.admin = {"apikey": "server-test-key"}
    item.tokens = {"alice": "user-session", "bob": "other-session"}
    item.secondary_base = "https://direct.example.invalid"
    item.state = {"created_by": smoke.MARKER, "fixture_id": "fixture-one", "accounts": {
        "alice": {"id": OWNER, "email": "qa@example.invalid", "password": "test-only"},
    }}
    return item


def stored_record():
    fingerprint = smoke.xlsx_fingerprint(workbook())
    return {"id": JOB, "user_id": OWNER, "status": "done", "artifact_status": "stored", "artifact": {
        "bucket": smoke.ARTIFACT_BUCKET, "key": f"{OWNER}/{JOB}/{fingerprint['sha256']}.xlsx",
        "sha256": fingerprint["sha256"], "size_bytes": fingerprint["size_bytes"],
    }}


def fixture_user():
    return {"email": "qa@example.invalid", "app_metadata": {
        "qa_creator": smoke.MARKER, "qa_fixture": "fixture-one",
    }}


def test_cleanup_refuses_an_unrelated_user_before_any_write(monkeypatch, tmp_path):
    item = fixture_smoke(tmp_path)
    calls = []
    monkeypatch.setattr(smoke, "request", lambda method, *a, **kw: calls.append(method) or response({
        "email": "qa@example.invalid", "app_metadata": {},
    }))
    with pytest.raises(smoke.SmokeFailure, match="non-fixture"):
        item.cleanup()
    assert calls == ["GET"]
    assert item.args.accounts_file.exists()


def test_cleanup_removes_exact_object_then_confirms_owner_prefix_empty_before_user(monkeypatch, tmp_path):
    item = fixture_smoke(tmp_path)
    record = stored_record()
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return response([] if "/object/list/" in url else fixture_user())

    monkeypatch.setattr(smoke, "request", request)
    monkeypatch.setattr(item, "owned_records", lambda owner: [record])
    monkeypatch.setattr(item, "sign_in", lambda *_: None)
    item.cleanup()
    assert [method for method, _, _ in calls] == ["GET", "POST", "DELETE", "POST", "DELETE"]
    assert calls[1][1].endswith("/logout?scope=global")
    assert calls[2][1].endswith("/object/workbench-results")
    assert calls[2][2]["json"] == {"prefixes": [record["artifact"]["key"]]}
    assert calls[3][2]["json"] == {"prefix": OWNER + "/", "limit": 1}
    assert calls[4][1].endswith("/admin/users/" + OWNER)
    assert not item.args.accounts_file.exists()


@pytest.mark.parametrize("change", ["foreign-owner", "foreign-path", "other-bucket", "traversal"])
def test_cleanup_rejects_any_object_outside_exact_fixture_scope(monkeypatch, tmp_path, change):
    item = fixture_smoke(tmp_path)
    record = stored_record()
    if change == "foreign-owner":
        record["user_id"] = FOREIGN
    elif change == "foreign-path":
        record["artifact"]["key"] = record["artifact"]["key"].replace(OWNER, FOREIGN)
    elif change == "other-bucket":
        record["artifact"]["bucket"] = "real-data"
    else:
        record["artifact"]["key"] = OWNER + "/../real.xlsx"
    calls = []
    monkeypatch.setattr(smoke, "request", lambda method, *a, **kw: calls.append(method) or response(fixture_user()))
    monkeypatch.setattr(item, "owned_records", lambda owner: [record])
    with pytest.raises(smoke.SmokeFailure):
        item.cleanup()
    assert calls == ["GET"]
    assert item.args.accounts_file.exists()


@pytest.mark.parametrize("status,artifact_status", [("running", "none"), ("done", "pending")])
def test_cleanup_rejects_tasks_that_could_upload_later(monkeypatch, tmp_path, status, artifact_status):
    item = fixture_smoke(tmp_path)
    record = {**stored_record(), "status": status, "artifact_status": artifact_status}
    calls = []
    monkeypatch.setattr(smoke, "request", lambda method, *a, **kw: calls.append(method) or response(fixture_user()))
    monkeypatch.setattr(item, "owned_records", lambda owner: [record])
    with pytest.raises(smoke.SmokeFailure, match="still create"):
        item.cleanup()
    assert calls == ["GET"]


def test_unknown_storage_objects_stop_user_deletion_without_widening_cleanup(monkeypatch, tmp_path):
    item = fixture_smoke(tmp_path)
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return response([{"name": "unrecorded-object"}] if "/object/list/" in url else fixture_user())

    monkeypatch.setattr(smoke, "request", request)
    monkeypatch.setattr(item, "owned_records", lambda owner: [])
    monkeypatch.setattr(item, "sign_in", lambda *_: None)
    with pytest.raises(smoke.SmokeFailure, match="unknown objects"):
        item.cleanup()
    assert not any(method == "DELETE" for method, _, _ in calls)
    assert item.args.accounts_file.exists()


def test_storage_failure_keeps_user_and_recovery_file(monkeypatch, tmp_path):
    item = fixture_smoke(tmp_path)
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url))
        if method == "DELETE" and "/object/" in url:
            raise smoke.SmokeFailure("storage unavailable")
        return response(fixture_user())

    monkeypatch.setattr(smoke, "request", request)
    monkeypatch.setattr(item, "owned_records", lambda owner: [stored_record()])
    monkeypatch.setattr(item, "sign_in", lambda *_: None)
    with pytest.raises(smoke.SmokeFailure, match="storage unavailable"):
        item.cleanup()
    assert not any(method == "DELETE" and "/admin/users/" in url for method, url in calls)
    assert item.args.accounts_file.exists()


def test_existing_qa_passwords_are_reused_without_creating_new_users(monkeypatch, tmp_path):
    item = fixture_smoke(tmp_path)
    signed_in = []
    monkeypatch.setattr(item, "sign_in", signed_in.append)
    monkeypatch.setattr(smoke, "request", lambda *a, **kw: pytest.fail("unexpected user creation"))
    item.prepare_accounts()
    assert signed_in == ["alice"]


def test_xlsx_check_rejects_magic_bytes_without_real_workbook_and_hashes_exact_bytes():
    with pytest.raises(smoke.SmokeFailure, match="valid XLSX"):
        smoke.xlsx_fingerprint(b"PKnot-a-zip")
    first = smoke.xlsx_fingerprint(workbook("one"))
    second = smoke.xlsx_fingerprint(workbook("two"))
    assert first["sha256"] != second["sha256"]
    assert first["zip_members"] == ["[Content_Types].xml", "xl/workbook.xml"]


def restart_fixture(monkeypatch, tmp_path, *, data=None, resident=False):
    item = fixture_smoke(tmp_path)
    baseline = smoke.xlsx_fingerprint(workbook())
    before = tmp_path / "before.xlsx"
    before.write_bytes(workbook())
    item.state["last_job_id"] = JOB
    item.state["artifacts"] = {JOB: {
        **baseline, "owner_id": OWNER, "company_names": {"600519": "贵州茅台"}, "evidence_before": str(before),
    }}
    calls = []

    def api(method, path, **kwargs):
        calls.append(path)
        if path.endswith("/result"):
            return response(content=workbook() if data is None else data)
        return response({"status": "done", "history_saved": True, "artifact_status": "stored",
                         "artifact_durable": True, "download_available": True,
                         "history_length": 5 if resident else 0, "result_path": "/local.xlsx" if resident else None})

    monkeypatch.setattr(item, "api", api)
    monkeypatch.setattr(item, "check_company_history", lambda *args: calls.append("company-history"))
    monkeypatch.setattr(item, "check_ownership", lambda *args, **kwargs: calls.append("owner-isolation"))
    monkeypatch.setattr(item, "check_rls", lambda *args, **kwargs: calls.append("database-rls"))
    monkeypatch.setattr(item, "check_storage_private", lambda *args: calls.append("private-storage"))
    return item, calls


def test_restart_requires_historical_download_with_identical_hash_and_zip(monkeypatch, tmp_path):
    item, calls = restart_fixture(monkeypatch, tmp_path)
    original_api = item.api
    downloads, artifacts = [], {}

    def api(method, path, **kwargs):
        if path.endswith("/result"):
            downloads.append(kwargs.get("base"))
        return original_api(method, path, **kwargs)

    monkeypatch.setattr(item, "api", api)
    monkeypatch.setattr(item, "capture_artifact", lambda label, data, digest: artifacts.update({label: data}))
    item.verify_restart()
    assert f"/jobs/{JOB}/result" in calls
    assert {"company-history", "owner-isolation", "database-rls", "private-storage"} <= set(calls)
    assert downloads == [item.base, item.secondary_base]
    assert artifacts["before"] == artifacts["after"] == artifacts["after-secondary"] == workbook()
    item.save()
    saved = json.loads(item.args.accounts_file.read_text())
    assert saved["artifacts"][JOB]["sha256"] == item.state["artifacts"][JOB]["sha256"]
    assert stat.S_IMODE(item.args.accounts_file.stat().st_mode) == 0o600


def test_restart_rejects_different_valid_workbook(monkeypatch, tmp_path):
    item, _ = restart_fixture(monkeypatch, tmp_path, data=workbook("different"))
    with pytest.raises(smoke.SmokeFailure, match="changed after restart"):
        item.verify_restart()


def test_restart_does_not_claim_restart_while_original_job_is_still_resident(monkeypatch, tmp_path):
    item, calls = restart_fixture(monkeypatch, tmp_path, resident=True)
    with pytest.raises(smoke.SmokeFailure, match="outside the live registry"):
        item.verify_restart()
    assert f"/jobs/{JOB}/result" not in calls


def test_rls_checks_select_only_safe_columns_and_deny_internal_artifact(monkeypatch, tmp_path):
    item = fixture_smoke(tmp_path)
    item.state["accounts"]["bob"] = {"id": FOREIGN}
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        params = kwargs.get("params", {})
        if kwargs.get("actor") == "alice" and params.get("select") != "artifact" and method == "GET":
            return response([{"id": JOB, "user_id": OWNER}] if params.get("id")
                            else [{"code": "600519", "user_id": OWNER}])
        return response([])

    monkeypatch.setattr(smoke, "request", request)
    item.check_rls(JOB)
    selects = [kw for method, url, kw in calls if method == "GET" and url.endswith("workbench_jobs")]
    assert any(kw.get("params", {}).get("select") == "artifact" and kw["expected"] == (403,) for kw in selects)
    assert all(kw["params"]["select"] in {"id,user_id,status,spec", "artifact"} for kw in selects if "params" in kw)
    deletion = [(method, kw) for method, _, kw in calls if method == "DELETE"]
    assert len(deletion) == 1 and deletion[0][1]["actor"] == "alice"
    assert deletion[0][1]["params"] == {"id": "eq." + JOB}
    assert deletion[0][1]["expected"] == (401, 403)
    assert calls[-1][0] == "GET" and calls[-1][2]["params"]["id"] == "eq." + JOB


@pytest.mark.parametrize('broken_table', ['workbench_jobs', 'workbench_watchlist'])
def test_disabled_rls_fails_against_a_proven_existing_owner_row(monkeypatch, tmp_path, broken_table):
    item = fixture_smoke(tmp_path)
    calls = []

    def request(method, url, **kwargs):
        calls.append((url, kwargs))
        table = url.rsplit('/', 1)[1]
        owner_row = {'id': JOB, 'user_id': OWNER, 'code': '600519'}
        visible = kwargs.get('actor') == 'alice' or table == broken_table
        return response([owner_row] if visible else [])

    monkeypatch.setattr(smoke, 'request', request)
    with pytest.raises(smoke.SmokeFailure, match='RLS exposed'):
        item.check_rls(JOB)
    job_reads = [kw for url, kw in calls if url.endswith('workbench_jobs')]
    assert job_reads[0]['actor'] == 'alice' and job_reads[1]['actor'] == 'bob'
    assert job_reads[0]['params'] == job_reads[1]['params']
    assert job_reads[0]['params']['id'] == 'eq.' + JOB


def test_missing_owner_control_cannot_produce_an_empty_set_false_pass(monkeypatch, tmp_path):
    item = fixture_smoke(tmp_path)
    calls = []
    monkeypatch.setattr(smoke, 'request', lambda *a, **kw: calls.append(kw['actor']) or response([]))
    with pytest.raises(smoke.SmokeFailure, match='owner control'):
        item.check_rls(JOB)
    assert calls == ['alice']


def test_restart_run_only_reads_existing_watchlists_before_verification(monkeypatch, tmp_path):
    item = fixture_smoke(tmp_path)
    item.args = SimpleNamespace(verify_restart=True, verify_history_actions=False, skip_job=False)
    calls = []
    monkeypatch.setattr(item, 'prepare_accounts', lambda: calls.append(('AUTH', 'existing-token-refresh')))
    monkeypatch.setattr(smoke, 'request', lambda method, *a, **kw: calls.append((method, 'anonymous-check')))

    def api(method, path, name='alice', **kwargs):
        calls.append((method, path))
        assert method == 'GET'
        return response({'items': [{'code': '600519' if name == 'alice' else '000001'}]})

    monkeypatch.setattr(item, 'api', api)
    monkeypatch.setattr(item, 'verify_restart', lambda: calls.append(('VERIFY', 'existing-history')))
    item.run()
    assert {method for method, _ in calls} == {'GET', 'AUTH', 'VERIFY'}


def test_two_routes_use_bob_for_negative_rerun_and_delete_preserving_owner_controls(monkeypatch, tmp_path):
    item = fixture_smoke(tmp_path)
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return response({'id': JOB})

    monkeypatch.setattr(smoke, 'request', request)
    item.check_ownership(JOB)
    for base in (item.base, item.secondary_base):
        selected = [(method, url, kw) for method, url, kw in calls if url.startswith(base + '/')]
        assert selected[0][0] == 'GET' and selected[0][2]['actor'] == 'alice'
        writes = [(method, url, kw) for method, url, kw in selected if method in {'POST', 'DELETE'}]
        assert {(method, url.removeprefix(base)) for method, url, _ in writes} == {
            ('POST', f'/jobs/{JOB}/cancel'), ('POST', f'/jobs/{JOB}/rerun'), ('DELETE', f'/jobs/{JOB}'),
        }
        assert all(kw['actor'] == 'bob' and kw['headers']['Authorization'] == 'Bearer other-session'
                   and kw['expected'] == (404,) for _, _, kw in writes)
        assert sum(method == 'GET' and kw.get('actor') == 'alice' for method, _, kw in selected) == 4


def history_actions_fixture(monkeypatch, tmp_path, *, returned_id='b' * 32, storage_missing='NoSuchKey'):
    item = fixture_smoke(tmp_path)
    data = workbook()
    fingerprint = smoke.xlsx_fingerprint(data)
    item.state['last_job_id'] = JOB
    item.state['artifacts'] = {JOB: {**fingerprint, 'company_names': {'600519': '贵州茅台'}}}
    spec = {'company_codes': ['600519'], 'years': [2023], 'report_types': ['annual'],
            'financial_data_source': 'none', 'financial_data_csv': None,
            'delete_pdf': True, 'save_parsed_text': True, 'company_names': {'600519': '贵州茅台'}}
    source = {'id': JOB, 'status': 'done', 'spec': spec, 'artifact_durable': True,
              'can_rerun': True, 'deletion_pending': False}
    child = {**source, 'id': returned_id}
    deleted, calls, artifacts = [], [], {}

    def api(method, path, **kwargs):
        calls.append((method, path, kwargs))
        if method == 'POST':
            return response({'job_id': returned_id, 'status': 'pending'})
        if method == 'DELETE':
            deleted.append(path.rsplit('/', 1)[1])
            return response()
        if path.endswith('/result'):
            return response(content=data)
        return response(source if path == f'/jobs/{JOB}' else child)

    def records(owner, child_id):
        if deleted:
            return []
        record = stored_record()
        record['id'] = child_id
        record['artifact']['key'] = f"{OWNER}/{child_id}/{record['artifact']['sha256']}.xlsx"
        return [record]

    monkeypatch.setattr(item, 'api', api)
    monkeypatch.setattr(item, 'owned_records', records)
    monkeypatch.setattr(item, 'wait_for_artifact', lambda *args: (child, data, fingerprint))
    for method in ('check_ownership', 'check_rls', 'check_storage_private'):
        monkeypatch.setattr(item, method, lambda *a, **kw: None)
    monkeypatch.setattr(item, 'capture_artifact', lambda label, value, digest: artifacts.update({label: value}))

    def storage_request(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return response({'code': storage_missing})

    monkeypatch.setattr(smoke, 'request', storage_request)
    return item, calls, deleted, artifacts


def test_rerun_delete_only_removes_new_job_and_preserves_source_bytes(monkeypatch, tmp_path):
    item, calls, deleted, artifacts = history_actions_fixture(monkeypatch, tmp_path)
    item.verify_history_actions()
    assert deleted == ['b' * 32]
    assert item.state['last_job_id'] == JOB and item.state['history_actions']['completed']
    assert artifacts['before'] == artifacts['after'] == artifacts['after-secondary'] == workbook()
    missing_checks = [(path, kw) for method, path, kw in calls if method == 'GET' and kw.get('expected') == (404,)]
    assert len(missing_checks) == 4
    assert {kw['base'] for _, kw in missing_checks} == {item.base, item.secondary_base}
    probes = [kw for method, path, kw in calls if method == 'GET' and '/storage/v1/object/' in path]
    assert len(probes) == 1 and len(probes[0]['params']['cacheNonce']) == 32


def test_rerun_returning_source_id_never_reaches_any_delete(monkeypatch, tmp_path):
    item, _, deleted, _ = history_actions_fixture(monkeypatch, tmp_path, returned_id=JOB)
    with pytest.raises(smoke.SmokeFailure, match='distinct task'):
        item.verify_history_actions()
    assert deleted == []


def test_missing_bucket_is_not_accepted_as_deleted_rerun_object(monkeypatch, tmp_path):
    item, _, _, _ = history_actions_fixture(monkeypatch, tmp_path, storage_missing='NoSuchBucket')
    with pytest.raises(smoke.SmokeFailure, match='does not prove'):
        item.verify_history_actions()
    assert item.state['history_actions']['completed'] is False
