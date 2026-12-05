"""Server-owned task history and watchlists in Supabase Postgres.

The service credential never leaves this module. Every user-facing query also
filters on the verified owner, even though service_role bypasses RLS. Browsers
can only SELECT their rows under RLS; only the worker writes task status.
The deployment has one API process/worker instance, matching JobRegistry.
"""

from __future__ import annotations

import os
import threading
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import requests

from .http_client import HTTP_TIMEOUT, http_request


INSTANCE_ID = str(uuid4())
JOBS = "workbench_jobs"
WATCHLIST = "workbench_watchlist"


class StoreUnavailable(RuntimeError):
    def __init__(self) -> None:
        super().__init__("任务历史与自选服务暂不可用，请稍后重试。")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def store_config() -> tuple[str, str]:
    url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    key = (os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or os.environ.get("SUPABASE_SECRET_KEY") or "").strip()
    try:
        parsed = urlsplit(url)
    except ValueError:
        raise StoreUnavailable() from None
    local = parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if not key or not parsed.netloc or (parsed.scheme != "https" and not local):
        raise StoreUnavailable()
    if key.startswith("sb_publishable_"):
        raise StoreUnavailable()
    return url, key


def _owner(user_id: str) -> str:
    return str(UUID(user_id))


class SupabaseWorkbenchStore:
    def __init__(self, url: str, key: str, instance_id: str = INSTANCE_ID):
        self.url = url
        self._key = key
        self.instance_id = instance_id

    def _request(self, method: str, table: str, *, params=None, body=None, prefer=None):
        headers = {"apikey": self._key, "Content-Type": "application/json"}
        # New secret keys are API gateway credentials, not JWTs. Legacy
        # service_role JWTs also occupy Authorization for self-hosted setups.
        if not self._key.startswith("sb_secret_"):
            headers["Authorization"] = f"Bearer {self._key}"
        if prefer:
            headers["Prefer"] = prefer
        try:
            response = http_request(
                method, f"{self.url}/rest/v1/{table}", headers=headers,
                params=params, json=body, timeout=HTTP_TIMEOUT, allow_redirects=False,
            )
        except requests.RequestException:
            raise StoreUnavailable() from None
        accepted = {200, 206} if method == "GET" else {200, 201, 204}
        if response.status_code not in accepted:
            # Never reflect request headers, response bodies, or credentials.
            raise StoreUnavailable()
        return response

    @staticmethod
    def _rows(response) -> list[dict[str, Any]]:
        try:
            rows = response.json()
        except ValueError:
            raise StoreUnavailable() from None
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise StoreUnavailable()
        return rows

    def reconcile_restart(self) -> None:
        """A new single-process API cannot continue a former process's work."""
        self._request("PATCH", JOBS, params={
            "instance_id": f"neq.{self.instance_id}",
            "status": "in.(pending,running)",
            "deletion_pending": "eq.false",
        }, body={
            "status": "interrupted", "updated_at": now_iso(), "finished_at": now_iso(),
            "error": "服务已重启，此任务中断。已完成的报告状态保留，可重新提交。",
        })

    def create_job(self, record: dict) -> None:
        self._request("POST", JOBS, body=record)

    def update_job(self, job_id: str, user_id: str, record: dict) -> None:
        rows = self._rows(self._request("PATCH", JOBS, params={
            "id": f"eq.{job_id}", "user_id": f"eq.{_owner(user_id)}",
            "instance_id": f"eq.{self.instance_id}",
            "deletion_pending": "eq.false",
        }, body=record, prefer="return=representation"))
        if len(rows) != 1:
            raise StoreUnavailable()

    def get_job(self, job_id: str, user_id: str) -> dict | None:
        rows = self._rows(self._request("GET", JOBS, params={
            "id": f"eq.{job_id}", "user_id": f"eq.{_owner(user_id)}", "limit": 1,
        }))
        return rows[0] if rows else None

    def update_artifact(self, job_id: str, user_id: str, artifact: dict, state: str, error=None) -> None:
        # Terminal artifact recovery is allowed after its original API exits.
        # Identity, lifecycle and the full immutable candidate must all match.
        rows = self._rows(self._request("PATCH", JOBS, params={
            "id": f"eq.{job_id}", "user_id": f"eq.{_owner(user_id)}", "status": "eq.done",
            "artifact->>key": f"eq.{artifact['key']}",
            "deletion_pending": "eq.false",
        }, body={"artifact_status": state, "artifact_error": error}, prefer="return=representation"))
        if len(rows) != 1:
            raise StoreUnavailable()

    def begin_delete(self, job_id: str, user_id: str) -> dict:
        rows = self._rows(self._request("PATCH", JOBS, params={
            "id": f"eq.{job_id}", "user_id": f"eq.{_owner(user_id)}",
            "status": "not.in.(pending,running)",
        }, body={"deletion_pending": True}, prefer="return=representation"))
        if len(rows) != 1:
            raise StoreUnavailable()
        return rows[0]

    def delete_job(self, job_id: str, user_id: str) -> None:
        rows = self._rows(self._request("DELETE", JOBS, params={
            "id": f"eq.{job_id}", "user_id": f"eq.{_owner(user_id)}", "deletion_pending": "eq.true",
        }, prefer="return=representation"))
        if len(rows) != 1:
            raise StoreUnavailable()

    def list_jobs(self, user_id: str, limit: int, offset: int) -> tuple[list[dict], int]:
        response = self._request("GET", JOBS, params={
            "user_id": f"eq.{_owner(user_id)}", "order": "created_at.desc,id.desc",
            "limit": limit, "offset": offset,
        }, prefer="count=exact")
        rows = self._rows(response)
        try:
            total = int(response.headers["Content-Range"].rsplit("/", 1)[1])
        except (KeyError, ValueError, IndexError):
            raise StoreUnavailable() from None
        return rows, total

    def list_watchlist(self, user_id: str) -> list[dict]:
        return self._rows(self._request("GET", WATCHLIST, params={
            "user_id": f"eq.{_owner(user_id)}", "order": "added_at.desc,code.asc",
            "select": "code,name,market,pinyin,supported,added_at",
        }))

    def put_watchlist(self, user_id: str, stock: dict) -> dict:
        body = {key: stock[key] for key in ("code", "name", "market", "pinyin", "supported")}
        body["user_id"] = _owner(user_id)
        rows = self._rows(self._request(
            "POST", WATCHLIST, params={"on_conflict": "user_id,code"},
            body=body, prefer="resolution=merge-duplicates,return=representation",
        ))
        if len(rows) != 1:
            raise StoreUnavailable()
        return {key: value for key, value in rows[0].items() if key != "user_id"}

    def delete_watchlist(self, user_id: str, code: str) -> None:
        self._request("DELETE", WATCHLIST, params={
            "user_id": f"eq.{_owner(user_id)}", "code": f"eq.{code}",
        })


_store: SupabaseWorkbenchStore | None = None
_lock = threading.Lock()


def get_store() -> SupabaseWorkbenchStore:
    global _store
    url, key = store_config()
    with _lock:
        if _store is None or _store.url != url or _store._key != key:
            candidate = SupabaseWorkbenchStore(url, key)
            candidate.reconcile_restart()
            _store = candidate
        return _store
