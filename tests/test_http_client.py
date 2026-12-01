"""Connection reuse must not retain a prior user's credentials or retry POST."""

import threading

import requests

from api import http_client


def test_sessions_are_thread_local_without_sticky_auth_cookies_or_retries(monkeypatch):
    monkeypatch.setattr(http_client, "_local", threading.local())
    calls = []

    def request(session, method, url, **kwargs):
        assert "Authorization" not in session.headers
        assert len(session.cookies) == 0
        assert session.get_adapter(url).max_retries.total == 0
        calls.append((session, method, kwargs["headers"]["Authorization"]))
        session.cookies.set("response-cookie", "must-not-be-reused")
        return object()

    monkeypatch.setattr(requests.Session, "request", request)
    for user in ("alice", "bob"):
        http_client.http_request("POST", "https://project.supabase.co/rest/v1/workbench_jobs",
                                 headers={"Authorization": user})
    other = threading.Thread(target=http_client.http_request,
                             args=("GET", "https://project.supabase.co/auth/v1/user"),
                             kwargs={"headers": {"Authorization": "other-thread"}})
    other.start()
    other.join(2)
    assert len(calls) == 3
    assert calls[0][0] is calls[1][0]
    assert calls[2][0] is not calls[0][0]
    assert [token for _, _, token in calls] == ["alice", "bob", "other-thread"]
