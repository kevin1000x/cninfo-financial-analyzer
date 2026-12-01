#!/usr/bin/env python3
"""Live, owner-isolated workbench acceptance using dedicated reusable QA users.

Reads only the named ignored env/QA files. Never prints credentials. No emails
are sent: admin-created QA accounts are confirmed explicitly. No pipeline stub
is enabled; a real analysis must finish and return a real xlsx to pass.
Run again after an API restart with --verify-restart; keep the same accounts
for browser acceptance, then --cleanup revokes sessions and removes only users
whose app_metadata matches this script's unique fixture marker.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import time
from urllib.parse import urlsplit
from uuid import uuid4

import requests


MARKER = "cninfo-workbench-smoke-v1"


class SmokeFailure(RuntimeError):
    pass


def check(condition, label):
    if not condition:
        raise SmokeFailure(label)


def env_file(path: Path) -> dict:
    values = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.removeprefix("export ").split("=", 1)
        values[name.strip()] = value.strip().strip('"').strip("'")
    return values


def request(method, url, *, expected=(200,), **kwargs):
    try:
        result = requests.request(method, url, timeout=30, allow_redirects=False, **kwargs)
    except requests.RequestException:
        raise SmokeFailure(f"{method} {urlsplit(url).path}: transport unavailable") from None
    check(result.status_code in expected,
          f"{method} {urlsplit(url).path}: expected {expected}, received {result.status_code}")
    return result


class Smoke:
    def __init__(self, args):
        self.args = args
        settings = env_file(args.env_file)
        self.supabase = settings["SUPABASE_URL"].rstrip("/")
        self.public_key = settings.get("SUPABASE_PUBLISHABLE_KEY") or settings["SUPABASE_ANON_KEY"]
        key = settings.get("SUPABASE_SERVICE_ROLE_KEY") or settings.get("SUPABASE_SECRET_KEY")
        check(bool(key), "server credential is missing")
        self.admin = {"apikey": key}
        if not key.startswith("sb_secret_"):
            self.admin["Authorization"] = f"Bearer {key}"
        self.base = args.api_base.rstrip("/")
        ignored = subprocess.run(["git", "check-ignore", "--quiet", str(args.accounts_file)],
                                 check=False, timeout=10)
        check(ignored.returncode == 0, "QA credential path must be gitignored")
        if args.accounts_file.exists():
            self.state = json.loads(args.accounts_file.read_text())
            check(self.state.get("created_by") == MARKER, "refusing an unrelated QA credentials file")
            check(self.state.get("supabase_url") == self.supabase, "QA credentials belong to a different project")
        else:
            check(not args.cleanup, "no QA accounts exist to clean up")
            nonce = uuid4().hex
            self.state = {"created_by": MARKER, "fixture_id": nonce, "supabase_url": self.supabase,
                          "accounts": {name: {"email": f"cninfo-qa-{nonce}-{name}@example.invalid",
                                              "password": secrets.token_urlsafe(30)}
                                       for name in ("alice", "bob")}}
            self.save()
        self.tokens = {}

    def save(self):
        path = self.args.accounts_file
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as stream:
            json.dump(self.state, stream, indent=2)
            stream.write("\n")

    def sign_in(self, name):
        account = self.state["accounts"][name]
        result = request("POST", f"{self.supabase}/auth/v1/token?grant_type=password",
                         headers={"apikey": self.public_key},
                         json={"email": account["email"], "password": account["password"]}).json()
        check(result["user"]["id"] == account["id"], "saved QA identity does not match password session")
        self.tokens[name] = result["access_token"]

    def prepare_accounts(self):
        for name, account in self.state["accounts"].items():
            if not account.get("id"):
                created = request("POST", f"{self.supabase}/auth/v1/admin/users", expected=(200, 201),
                                  headers=self.admin, json={
                                      "email": account["email"], "password": account["password"],
                                      "email_confirm": True,
                                      "app_metadata": {"qa_creator": MARKER, "qa_fixture": self.state["fixture_id"]},
                                  }).json()
                account["id"] = created["id"]
                self.save()
            self.sign_in(name)
        print("PASS dedicated QA accounts: existing passwords reused; no email sent", flush=True)

    def headers(self, name):
        return {"Authorization": f"Bearer {self.tokens[name]}"}

    def api(self, method, path, name="alice", expected=(200,), **kwargs):
        return request(method, self.base + path, headers=self.headers(name), expected=expected, **kwargs)

    def own_history(self, job_id):
        items = self.api("GET", "/me/jobs?limit=100").json()["items"]
        return next((row for row in items if row["id"] == job_id), None)

    def check_watchlists(self):
        for name in ("alice", "bob"):
            for code in ("600519", "000001"):
                self.api("DELETE", f"/me/watchlist/{code}", name, expected=(204,))
        self.api("PUT", "/me/watchlist/600519")
        self.api("PUT", "/me/watchlist/000001", "bob")
        alice = self.api("GET", "/me/watchlist").json()["items"]
        bob = self.api("GET", "/me/watchlist", "bob").json()["items"]
        check({row["code"] for row in alice} == {"600519"}, "Alice watchlist isolation failed")
        check({row["code"] for row in bob} == {"000001"}, "Bob watchlist isolation failed")
        print("PASS watchlists: canonical symbols, persistence, account isolation", flush=True)

    def check_rls(self, job_id):
        auth = {"apikey": self.public_key, **self.headers("alice")}
        foreign = self.state["accounts"]["bob"]["id"]
        for table in ("workbench_jobs", "workbench_watchlist"):
            base = f"{self.supabase}/rest/v1/{table}"
            rows = request("GET", base, headers=auth, params={"user_id": f"eq.{foreign}"}).json()
            check(rows == [], f"{table}: RLS disclosed another account")
            request("GET", base, headers={"apikey": self.public_key}, expected=(401, 403))
        own = request("GET", f"{self.supabase}/rest/v1/workbench_jobs", headers=auth,
                      params={"id": f"eq.{job_id}"}).json()
        check(len(own) == 1, "owner cannot select persisted task")
        request("PATCH", f"{self.supabase}/rest/v1/workbench_jobs", headers=auth,
                params={"id": f"eq.{job_id}"}, json={"status": "done"}, expected=(401, 403))
        print("PASS database RLS: owner read only; foreign/anonymous access and fabricated status denied", flush=True)

    def run(self):
        self.prepare_accounts()
        request("GET", self.base + "/me/jobs", expected=(401, 403))
        self.check_watchlists()
        if self.args.skip_job:
            print("SKIP analysis/result/restart acceptance (explicit --skip-job)", flush=True)
            return
        if self.args.verify_restart:
            job_id = self.state.get("last_job_id")
            check(bool(job_id), "no earlier QA task is recorded")
            task = self.api("GET", f"/jobs/{job_id}").json()
            check(self.own_history(job_id) is not None, "task history disappeared after restart")
            check(task["status"] in {"done", "error", "cancelled", "interrupted"}, "old task still claims to run")
            check(not task["download_available"], "expired process artifact claimed downloadable")
            self.api("GET", f"/jobs/{job_id}/result", expected=(410,))
            self.check_rls(job_id)
            print("PASS restart: history survives; unfinished work is terminal; local artifact expired", flush=True)
            return
        created = self.api("POST", "/jobs", json={"company_codes": [self.args.code], "years": [self.args.year],
                                                  "financial_data_source": "none"}).json()
        job_id = created["job_id"]
        self.state["last_job_id"] = job_id
        self.save()
        check(self.own_history(job_id) is not None, "task not persisted before acknowledgement")
        for path in (f"/jobs/{job_id}", f"/jobs/{job_id}/stream", f"/jobs/{job_id}/result"):
            self.api("GET", path, "bob", expected=(404,))
        self.api("POST", f"/jobs/{job_id}/cancel", "bob", expected=(404,))
        self.check_rls(job_id)
        print("PASS task ownership: other account cannot inspect, stream, download, or cancel", flush=True)
        if self.args.stop_after_create:
            print("STOP task created; restart the API, then run --verify-restart", flush=True)
            return
        deadline = time.monotonic() + self.args.wait_seconds
        last = None
        while time.monotonic() < deadline:
            task = self.api("GET", f"/jobs/{job_id}").json()
            progress = task["progress"]
            view = (task["status"], progress["done"], progress["total"])
            if view != last:
                print(f"TASK status={view[0]} processed={view[1]}/{view[2]}", flush=True)
                last = view
            if task["status"] in {"done", "error", "cancelled", "interrupted"}:
                check(task["status"] == "done", "real pipeline did not complete successfully; inspect task in UI")
                if not task["history_saved"]:
                    # Worker completion can be observed while the terminal
                    # database write is in flight. Keep polling (GET retries a
                    # failed save) and require saved=true before declaring PASS.
                    time.sleep(1)
                    continue
                check(task["rows"] > 0 and task["download_available"], "real pipeline returned no downloadable rows")
                data = self.api("GET", f"/jobs/{job_id}/result").content
                check(data.startswith(b"PK"), "download is not an xlsx ZIP container")
                print("PASS real analysis, saved terminal history and authenticated xlsx download", flush=True)
                return
            time.sleep(1)
        raise SmokeFailure("task or terminal history still pending after wait limit; no completion claim made")

    def cleanup(self):
        for name, account in self.state["accounts"].items():
            if not account.get("id") or account.get("deleted"):
                continue
            current = request("GET", f"{self.supabase}/auth/v1/admin/users/{account['id']}", headers=self.admin).json()
            metadata = current.get("app_metadata", {})
            check(metadata.get("qa_creator") == MARKER
                  and metadata.get("qa_fixture") == self.state["fixture_id"]
                  and current["email"] == account["email"], "refusing cleanup of a non-fixture user")
            self.sign_in(name)
            request("POST", f"{self.supabase}/auth/v1/logout?scope=global", expected=(200, 204),
                    headers={"apikey": self.public_key, **self.headers(name)})
            request("DELETE", f"{self.supabase}/auth/v1/admin/users/{account['id']}",
                    expected=(200, 204), headers=self.admin)
            account["deleted"] = True
            account.pop("password", None)
            self.save()
        self.args.accounts_file.unlink()
        print("PASS QA cleanup: global sign-out, fixture users deleted, owner rows cascade removed", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-base", default="http://127.0.0.1:8000")
    parser.add_argument("--env-file", type=Path, default=Path(".env.local"))
    parser.add_argument("--accounts-file", type=Path, default=Path(".env.qa.json"))
    parser.add_argument("--code", default="600519")
    parser.add_argument("--year", type=int, default=2023)
    parser.add_argument("--wait-seconds", type=int, default=600)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--skip-job", action="store_true")
    mode.add_argument("--stop-after-create", action="store_true")
    mode.add_argument("--verify-restart", action="store_true")
    mode.add_argument("--cleanup", action="store_true")
    args = parser.parse_args()
    try:
        smoke = Smoke(args)
        smoke.cleanup() if args.cleanup else smoke.run()
    except SmokeFailure as error:
        print(f"FAIL {error}", flush=True)
        return 1
    except Exception as error:
        print(f"FAIL configuration/response format ({type(error).__name__}); credentials suppressed", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
