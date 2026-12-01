"""Per-thread HTTP connections for Auth and server-side PostgREST requests.

Sessions are never shared across worker threads. Each request supplies its own
authorization headers; no bearer token is retained in Session.headers. No
automatic retries, especially for non-idempotent task creation requests.
"""

import threading

import requests
from requests.adapters import HTTPAdapter


# Observed fresh TLS requests to the hosted project take about six seconds.
# Separate connect/read timeouts cover that latency without unlimited waits.
HTTP_TIMEOUT = (10, 25)
_local = threading.local()


def http_request(method, url, **kwargs):
    session = getattr(_local, "session", None)
    if session is None:
        session = requests.Session()
        adapter = HTTPAdapter(pool_connections=4, pool_maxsize=4, max_retries=0)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        _local.session = session
    # The APIs authenticate with explicit headers only. Never carry a cookie
    # from an earlier user's response into a later request on this thread.
    session.cookies.clear()
    try:
        return session.request(method, url, **kwargs)
    finally:
        session.cookies.clear()
