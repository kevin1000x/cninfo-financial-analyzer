"""Append-only, allowlisted QA evidence. Never record HTTP bodies or headers."""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import uuid4


def utc_stamp():
    return datetime.now(timezone.utc).isoformat()


def public_target(url):
    parts = urlsplit(url)
    host = parts.hostname or ''
    if not re.fullmatch(r'[A-Za-z0-9.-]+', host):
        return ':redacted-target'
    origin = parts.scheme + '://' + host + (':' + str(parts.port) if parts.port else '')
    path = parts.path if parts.path in {'', '/', '/api/proxy', '/release.json'} else '/:redacted-path'
    return origin + path


def safe_route(url):
    """Keep operation names, replacing identities and removing every query."""
    path = urlsplit(url).path
    if path.startswith('/api/proxy/'):
        path = path[len('/api/proxy'):]
    if path.startswith('/auth/v1/admin/users/'):
        return '/auth/v1/admin/users/:user'
    if path.startswith('/storage/v1/object/'):
        pieces = path.split('/')
        kind = pieces[4] if len(pieces) > 4 else ''
        if kind in {'public', 'authenticated', 'list'}:
            return f'/storage/v1/object/{kind}/:bucket' + ('/:object' if kind != 'list' else '')
        return '/storage/v1/object/:bucket/:object'
    if path.startswith('/storage/v1/bucket/'):
        return '/storage/v1/bucket/:bucket'
    path = re.sub(r'/jobs/[^/]+', '/jobs/:job', path)
    path = re.sub(r'/watchlist/[^/]+', '/watchlist/:code', path)
    allowed = {
        '/healthz', '/readyz', '/stocks', '/me/jobs', '/me/watchlist', '/jobs',
        '/jobs/:job', '/jobs/:job/result', '/jobs/:job/stream', '/jobs/:job/cancel', '/jobs/:job/rerun',
        '/me/watchlist/:code', '/auth/v1/token', '/auth/v1/logout', '/auth/v1/admin/users',
        '/rest/v1/workbench_jobs', '/rest/v1/workbench_watchlist', '/release.json',
    }
    return path if path in allowed else '/:redacted-route'


class EvidenceRecorder:
    def __init__(self, root, mode, source_commit, *, primary, secondary, supabase, release_url, read_only=False):
        if not re.fullmatch(r'[0-9a-f]{40}', source_commit):
            raise ValueError('Evidence requires a full source commit')
        if mode not in {'baseline', 'verify-restart', 'verify-history-actions', 'skip-job', 'cleanup'}:
            raise ValueError('Invalid evidence mode')
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ-') + uuid4().hex[:8]
        self.directory = self.root / (self.run_id + '-' + mode)
        self.directory.mkdir(mode=0o700)
        self.read_only = read_only
        self.endpoints = [(value.rstrip('/'), label) for value, label in (
            (primary, 'primary-api'), (secondary or '', 'secondary-api'),
            (supabase, 'supabase'), (release_url, 'release-manifest'),
        ) if value]
        self.run = {'schema_version': 1, 'run_id': self.run_id, 'mode': mode,
                    'source_commit': source_commit, 'started_at_utc': utc_stamp(),
                    'endpoints': {label: public_target(base) for base, label in self.endpoints},
                    'script_sha256': {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                                      for name in ('smoke_workbench.py', 'smoke_evidence.py')},
                    'auth_note': 'Existing QA password sessions may be refreshed; credentials are not evidence.',
                    'platform_restart': 'External platform events must be supplied separately by the release operator.'}
        self._write_json('run.json', self.run)

    def _write_json(self, name, body):
        self._write_bytes(name, (json.dumps(body, ensure_ascii=False, indent=2) + '\n').encode())

    def _write_bytes(self, name, data):
        if Path(name).name != name:
            raise ValueError('Evidence filename must be local')
        fd = os.open(self.directory / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as target:
            target.write(data)

    def _append(self, body):
        entry = {'schema_version': 1, 'run_id': self.run_id, 'timestamp_utc': utc_stamp(), **body}
        fd = os.open(self.directory / 'requests.jsonl', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, 'a') as target:
            target.write(json.dumps(entry, ensure_ascii=False) + '\n')

    def http(self, method, url, actor, expected, status, elapsed_ms, error_type=None, params=None):
        label = next((label for base, label in sorted(self.endpoints, key=lambda item: -len(item[0]))
                      if url == base or url.startswith(base + '/') or url.startswith(base + '?')), 'other')
        role = {'alice': 'A', 'bob': 'B', 'anonymous': 'anonymous', 'admin': 'service'}.get(actor, 'unspecified')
        context = {}
        target = (params or {}).get('id', '')
        if isinstance(target, str) and re.fullmatch(r'eq\.[0-9a-f]{32}', target):
            context['job_id'] = target[3:]
        else:
            match = re.search(r'/jobs/([0-9a-f]{32})(?:/|$)', urlsplit(url).path)
            if match:
                context['job_id'] = match.group(1)
        if (params or {}).get('select') == 'artifact':
            context['column_scope'] = 'internal-artifact'
        self._append({'event': 'http', 'endpoint': label, 'route': safe_route(url), 'method': method.upper(),
                      'actor': role, 'expected_status': list(expected), 'status': status,
                      'elapsed_ms': elapsed_ms, 'error_type': error_type, **context})

    def checkpoint(self, label, **values):
        if not re.fullmatch(r'[a-z0-9_]+', label):
            raise ValueError('Checkpoint labels must be fixed identifiers')
        allowed = {'job_id', 'source_job_id', 'child_job_id', 'history_length', 'local_path_present',
                   'artifact_durable', 'sha256', 'size_bytes', 'source_commit', 'finaudit_commit', 'status'}
        if set(values) - allowed:
            raise ValueError('Unreviewed evidence field')
        for key, value in values.items():
            if key.endswith('job_id') and not re.fullmatch(r'[0-9a-f]{32}', value):
                raise ValueError('Invalid evidence task identity')
            if key.endswith('commit') and not re.fullmatch(r'[0-9a-f]{40}', value):
                raise ValueError('Invalid evidence source version')
            if key == 'sha256' and not re.fullmatch(r'[0-9a-f]{64}', value):
                raise ValueError('Invalid evidence digest')
            if key == 'status' and value not in {
                'pending', 'running', 'done', 'error', 'cancelled', 'interrupted', 'deleted',
            }:
                raise ValueError('Invalid evidence status')
        self._append({'event': 'checkpoint', 'label': label, **values})

    def artifact(self, label, data, fingerprint):
        if not re.fullmatch(r'[a-z][a-z0-9-]*', label):
            raise ValueError('Invalid artifact label')
        if hashlib.sha256(data).hexdigest() != fingerprint['sha256'] or len(data) != fingerprint['size_bytes']:
            raise ValueError('Evidence bytes differ from the fingerprint')
        if not all(re.fullmatch(r'[A-Za-z0-9_./\[\]-]+', item) for item in fingerprint['zip_members']):
            raise ValueError('Unreviewed ZIP member name in evidence')
        self._write_bytes(label + '.xlsx', data)
        self._write_json(label + '.json', {key: fingerprint[key] for key in ('sha256', 'size_bytes', 'zip_members')})
        return str(self.directory / (label + '.xlsx'))

    def finish(self, passed, error_type=None):
        self._write_json('outcome.json', {
            'run_id': self.run_id, 'finished_at_utc': utc_stamp(),
            'passed': bool(passed), 'error_type': error_type,
        })
