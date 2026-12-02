"""Evidence must retain real bytes and failed requests without private inputs."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from scripts import smoke_workbench as smoke
from scripts.smoke_evidence import EvidenceRecorder


JOB = 'a' * 32


def recorder(tmp_path, *, read_only=False):
    return EvidenceRecorder(tmp_path, 'verify-restart' if read_only else 'baseline', 'f' * 40,
                            primary='https://app.example.invalid/api/proxy',
                            secondary='https://direct.example.invalid', supabase='https://db.example.invalid',
                            release_url='https://app.example.invalid/release.json', read_only=read_only)


def test_failed_http_status_is_recorded_before_assertion_without_body_headers_or_query(monkeypatch, tmp_path):
    evidence = recorder(tmp_path)
    monkeypatch.setattr(smoke, 'EVIDENCE', evidence)
    secret, email = 'never-store-this-password', 'private-user@example.invalid'
    result = SimpleNamespace(status_code=503, text=secret + email, headers={'Authorization': secret})
    monkeypatch.setattr(requests, 'request', lambda *a, **kw: result)
    with pytest.raises(smoke.SmokeFailure, match='received 503'):
        smoke.request('GET', 'https://db.example.invalid/rest/v1/workbench_jobs?secret=' + secret,
                      actor='bob', headers={'Authorization': secret},
                      params={'id': 'eq.' + JOB, 'email': email}, json={'password': secret})
    evidence.finish(False, 'SmokeFailure')
    raw = '\n'.join(p.read_text() for p in evidence.directory.glob('*.json*'))
    assert secret not in raw and email not in raw and 'Authorization' not in raw
    event = json.loads((evidence.directory / 'requests.jsonl').read_text())
    assert (event['actor'], event['job_id'], event['status']) == ('B', JOB, 503)
    assert event['route'] == '/rest/v1/workbench_jobs'
    assert event['timestamp_utc'] and event['elapsed_ms'] >= 0


def test_network_failure_is_evidence_and_never_implicitly_retried(monkeypatch, tmp_path):
    evidence = recorder(tmp_path)
    monkeypatch.setattr(smoke, 'EVIDENCE', evidence)
    calls = []

    def transport(*args, **kwargs):
        calls.append(1)
        raise requests.Timeout('secret-transport-detail')

    monkeypatch.setattr(requests, 'request', transport)
    with pytest.raises(smoke.SmokeFailure, match='transport unavailable'):
        smoke.request('GET', 'https://app.example.invalid/api/proxy/jobs/' + JOB)
    event = json.loads((evidence.directory / 'requests.jsonl').read_text())
    assert calls == [1] and event['status'] is None and event['error_type'] == 'Timeout'
    assert 'secret-transport-detail' not in json.dumps(event)


def test_restart_transport_guard_allows_token_refresh_but_blocks_application_writes(monkeypatch, tmp_path):
    evidence = recorder(tmp_path, read_only=True)
    monkeypatch.setattr(smoke, 'EVIDENCE', evidence)
    calls = []
    monkeypatch.setattr(requests, 'request', lambda method, url, **kw:
                        calls.append((method, url)) or SimpleNamespace(status_code=200))
    smoke.request('POST', 'https://db.example.invalid/auth/v1/token?grant_type=password', actor='alice')
    smoke.request('GET', 'https://app.example.invalid/api/proxy/jobs/' + JOB)
    for method, path in [('DELETE', '/jobs/' + JOB), ('POST', '/jobs/' + JOB + '/rerun'),
                         ('PUT', '/me/watchlist/600519'), ('PATCH', '/rest/v1/workbench_jobs'),
                         ('POST', '/auth/v1/admin/users')]:
        with pytest.raises(smoke.SmokeFailure, match='must not mutate'):
            smoke.request(method, 'https://app.example.invalid' + path)
    assert len(calls) == 2


def test_unique_runs_preserve_exact_xlsx_bytes_and_provenance(tmp_path):
    import hashlib
    data = b'exact downloaded bytes'
    fingerprint = {'sha256': hashlib.sha256(data).hexdigest(), 'size_bytes': len(data),
                   'zip_members': ['[Content_Types].xml', 'xl/workbook.xml']}
    first = recorder(tmp_path)
    second = recorder(tmp_path, read_only=True)
    before = first.artifact('before', data, fingerprint)
    second.artifact('before', Path(before).read_bytes(), fingerprint)
    after = second.artifact('after', data, fingerprint)
    assert Path(before).read_bytes() == Path(after).read_bytes() == data
    assert first.directory != second.directory
    with pytest.raises(FileExistsError):
        first.artifact('before', b'exact downloaded bytes', fingerprint)
    run = json.loads((first.directory / 'run.json').read_text())
    assert run['source_commit'] == 'f' * 40 and run['started_at_utc']
    assert run['endpoints']['secondary-api'] == 'https://direct.example.invalid'
    assert len(run['script_sha256']['smoke_workbench.py']) == 64
    with pytest.raises(ValueError, match='Unreviewed evidence field'):
        first.checkpoint('unsafe', headers={'Authorization': 'secret'})
