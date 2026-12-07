#!/usr/bin/env python3
"""Live, owner-isolated workbench acceptance using dedicated reusable QA users.

Reads only the named ignored env/QA files. Never prints credentials. No emails
are sent: admin-created QA accounts are confirmed explicitly. No pipeline stub
is enabled; a real analysis must finish and return a real xlsx to pass.
Run again after an API restart with --verify-restart; keep the same accounts
for browser acceptance, then --cleanup removes exact fixture Storage objects,
revokes sessions and removes only users with matching fixture app_metadata.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import time
from urllib.parse import urlsplit
from uuid import UUID, uuid4
import zipfile

import requests

try:
    from .smoke_evidence import EvidenceRecorder, safe_route
except ImportError:
    from smoke_evidence import EvidenceRecorder, safe_route


MARKER = "cninfo-workbench-smoke-v1"
ARTIFACT_BUCKET = "workbench-results"
JOB_ID = re.compile(r"[0-9a-f]{32}")
SHA256 = re.compile(r"[0-9a-f]{64}")
TERMINAL = {"done", "error", "cancelled", "interrupted"}
EVIDENCE = None


class SmokeFailure(RuntimeError):
    pass


def check(condition, label):
    if not condition:
        raise SmokeFailure(label)


def xlsx_fingerprint(data):
    """Check actual XLSX structure and CRCs before preserving its byte hash."""
    check(0 < len(data) <= 20 * 1024 * 1024, "result size is outside QA acceptance bounds")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = sorted(archive.namelist())
            check({"[Content_Types].xml", "xl/workbook.xml"} <= set(members), "download lacks XLSX workbook parts")
            check(sum(item.file_size for item in archive.infolist()) <= 256 * 1024 * 1024,
                  "expanded workbook is outside QA acceptance bounds")
            check(archive.testzip() is None, "downloaded workbook has a ZIP checksum failure")
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
        raise SmokeFailure("download is not a valid XLSX ZIP container") from None
    return {"sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data), "zip_members": members}


def artifact_key(record, owner):
    """Never let a stored path widen cleanup beyond one verified owner/job/hash."""
    try:
        canonical_owner = str(UUID(owner))
    except (TypeError, ValueError, AttributeError):
        raise SmokeFailure("invalid fixture owner identity") from None
    check(canonical_owner == owner and record.get("user_id") == owner, "artifact owner does not match fixture")
    job_id = record.get("id", "")
    check(isinstance(job_id, str) and JOB_ID.fullmatch(job_id), "invalid fixture job identity")
    artifact = record.get("artifact")
    check(isinstance(artifact, dict), "fixture artifact metadata is missing")
    digest = artifact.get("sha256", "")
    check(isinstance(digest, str) and SHA256.fullmatch(digest), "invalid fixture artifact digest")
    expected = f"{owner}/{job_id}/{digest}.xlsx"
    check(artifact.get("bucket") == ARTIFACT_BUCKET and artifact.get("key") == expected,
          "refusing artifact outside the exact fixture owner/job path")
    return expected


def env_file(path: Path) -> dict:
    values = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.removeprefix("export ").split("=", 1)
        values[name.strip()] = value.strip().strip('"').strip("'")
    return values


def request(method, url, *, expected=(200,), actor="anonymous", **kwargs):
    method = method.upper()
    if EVIDENCE and EVIDENCE.read_only:
        check(method in {"GET", "HEAD"} or (method == "POST" and urlsplit(url).path == "/auth/v1/token"),
              "restart verification must not mutate application data")
    started = time.monotonic()
    try:
        result = requests.request(method, url, timeout=30, allow_redirects=False, **kwargs)
    except requests.RequestException as exc:
        if EVIDENCE:
            EVIDENCE.http(method, url, actor, expected, None, round((time.monotonic() - started) * 1000),
                          type(exc).__name__, params=kwargs.get("params"))
        raise SmokeFailure(f"{method} {safe_route(url)}: transport unavailable") from None
    if EVIDENCE:
        EVIDENCE.http(method, url, actor, expected, result.status_code,
                      round((time.monotonic() - started) * 1000), params=kwargs.get("params"))
    check(result.status_code in expected,
          f"{method} {safe_route(url)}: expected {expected}, received {result.status_code}")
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
        self.secondary_base = (getattr(args, "secondary_api_base", None) or "").rstrip("/")
        ignored = subprocess.run(["git", "check-ignore", "--quiet", str(args.accounts_file)],
                                 check=False, timeout=10)
        check(ignored.returncode == 0, "QA credential path must be gitignored")
        check(not args.accounts_file.is_symlink(), "QA credential path must not be a symlink")
        if args.accounts_file.exists():
            self.state = json.loads(args.accounts_file.read_text())
            check(self.state.get("created_by") == MARKER, "refusing an unrelated QA credentials file")
            check(self.state.get("supabase_url") == self.supabase, "QA credentials belong to a different project")
        else:
            check(not args.cleanup, "no QA accounts exist to clean up")
            check(not args.verify_restart and not args.verify_history_actions,
                  "verification requires the existing QA baseline; no accounts were created")
            nonce = uuid4().hex
            self.state = {"created_by": MARKER, "fixture_id": nonce, "supabase_url": self.supabase,
                          "accounts": {name: {"email": f"cninfo-qa-{nonce}-{name}@example.invalid",
                                              "password": secrets.token_urlsafe(30)}
                                       for name in ("alice", "bob")}}
            self.save()
        self.tokens = {}
        self.evidence = None

    def checkpoint(self, label, **values):
        if getattr(self, "evidence", None):
            self.evidence.checkpoint(label, **values)

    def capture_artifact(self, label, data, fingerprint):
        if getattr(self, "evidence", None):
            return self.evidence.artifact(label, data, fingerprint)
        return None

    def start_evidence(self):
        global EVIDENCE
        mode = next((name.replace("_", "-") for name in
                     ("verify_restart", "verify_history_actions", "skip_job", "cleanup")
                     if getattr(self.args, name, False)), "baseline")
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        self.evidence = EvidenceRecorder(self.args.evidence_dir, mode, head,
                                         primary=self.base, secondary=self.secondary_base,
                                         supabase=self.supabase, release_url=self.args.release_url,
                                         read_only=self.args.verify_restart)
        EVIDENCE = self.evidence
        if not self.args.cleanup:
            release = request("GET", self.args.release_url).json()
            check(release.get("source_commit") == head, "deployed frontend source differs from this checkout")
            self.checkpoint("deployed_version", source_commit=release["source_commit"],
                            finaudit_commit=release["finaudit_commit"])

    def save(self):
        path = self.args.accounts_file
        check(not path.is_symlink(), "QA credential path must not be a symlink")
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as stream:
            json.dump(self.state, stream, indent=2)
            stream.write("\n")

    def sign_in(self, name):
        account = self.state["accounts"][name]
        result = request("POST", f"{self.supabase}/auth/v1/token?grant_type=password",
                         actor=name,
                         headers={"apikey": self.public_key},
                         json={"email": account["email"], "password": account["password"]}).json()
        check(result["user"]["id"] == account["id"], "saved QA identity does not match password session")
        self.tokens[name] = result["access_token"]

    def prepare_accounts(self):
        for name, account in self.state["accounts"].items():
            check(not account.get("deleted"), "fixture account was already deleted; use a new QA file")
            if not account.get("id"):
                check(not getattr(self.args, "verify_restart", False)
                      and not getattr(self.args, "verify_history_actions", False),
                      "verification requires both existing fixture accounts")
                created = request("POST", f"{self.supabase}/auth/v1/admin/users", expected=(200, 201),
                                  actor="admin",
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

    def api(self, method, path, name="alice", expected=(200,), *, base=None, **kwargs):
        return request(method, (base or self.base) + path, headers=self.headers(name),
                       actor=name, expected=expected, **kwargs)

    def own_history(self, job_id):
        items = self.api("GET", "/me/jobs?limit=100").json()["items"]
        return next((row for row in items if row["id"] == job_id), None)

    def owned_records(self, owner, job_id=None):
        rows, offset = [], 0
        while True:
            params = {"user_id": f"eq.{owner}", "select": "id,user_id,status,artifact_status,artifact",
                      "order": "id.asc", "limit": 1000, "offset": offset}
            if job_id:
                params["id"] = f"eq.{job_id}"
            page = request("GET", f"{self.supabase}/rest/v1/workbench_jobs", headers=self.admin,
                           actor="admin", expected=(200, 206), params=params).json()
            check(isinstance(page, list) and all(
                isinstance(row, dict) and row.get("user_id") == owner for row in page
            ), "fixture task query returned unexpected owners")
            rows.extend(page)
            if len(page) < 1000:
                return rows
            offset += 1000
            check(offset < 10000, "fixture cleanup query exceeded safety bounds")

    def check_company_history(self, job_id, expected):
        history = self.own_history(job_id)
        check(history is not None, "task history is missing")
        names = history.get("spec", {}).get("company_names", {})
        check(bool(expected) and all(names.get(code) == name for code, name in expected.items()),
              "persisted task history lost the selected company name")

    def check_ownership(self, job_id, *, mutations=True):
        bases = [self.base, getattr(self, "secondary_base", "")]
        check(all(bases) and len(set(bases)) == 2, "full isolation acceptance requires two distinct API bases")
        for base in bases:
            own = self.api("GET", f"/jobs/{job_id}", base=base).json()
            check(own.get("id") == job_id, "owner control cannot read the existing isolation target")
            self.checkpoint("owner_api_control", job_id=job_id)
            for path in (f"/jobs/{job_id}", f"/jobs/{job_id}/stream", f"/jobs/{job_id}/result"):
                self.api("GET", path, name="bob", expected=(404,), base=base)
            if mutations:
                for method, suffix in (("POST", "/cancel"), ("POST", "/rerun"), ("DELETE", "")):
                    self.api(method, f"/jobs/{job_id}{suffix}", name="bob", expected=(404,), base=base)
                    preserved = self.api("GET", f"/jobs/{job_id}", base=base).json()
                    check(preserved.get("id") == job_id, "negative ownership probe removed the source task")
            request("GET", base + f"/jobs/{job_id}/result", expected=(401, 403))

    def check_storage_private(self, job_id, fingerprint):
        owner = self.state["accounts"]["alice"]["id"]
        records = self.owned_records(owner, job_id)
        check(len(records) == 1, "persisted artifact task is missing")
        key = artifact_key(records[0], owner)
        stored = records[0]["artifact"]
        check(stored["sha256"] == fingerprint["sha256"] and stored.get("size_bytes") == fingerprint["size_bytes"],
              "persisted artifact metadata differs from downloaded bytes")
        bucket = request("GET", f"{self.supabase}/storage/v1/bucket/{ARTIFACT_BUCKET}",
                         headers=self.admin, actor="admin").json()
        check(bucket.get("public") is False, "artifact bucket must remain private")
        request("GET", f"{self.supabase}/storage/v1/object/public/{ARTIFACT_BUCKET}/{key}",
                expected=(400, 401, 403, 404))
        request("GET", f"{self.supabase}/storage/v1/object/authenticated/{ARTIFACT_BUCKET}/{key}",
                headers={"apikey": self.public_key, **self.headers("bob")},
                actor="bob", expected=(400, 401, 403, 404))

    def verify_restart(self):
        job_id = self.state.get("last_job_id")
        baseline = self.state.get("artifacts", {}).get(job_id)
        check(bool(job_id) and isinstance(baseline, dict),
              "complete and record a real durable download before restart acceptance")
        check(baseline.get("owner_id") == self.state["accounts"]["alice"]["id"], "saved artifact owner changed")
        task = self.api("GET", f"/jobs/{job_id}").json()
        check(task.get("history_length") == 0 and task.get("result_path") is None,
              "restart acceptance requires a historical task outside the live registry")
        self.checkpoint("historical_runtime_control", job_id=job_id, history_length=0, local_path_present=False)
        check(task["status"] == "done" and task.get("history_saved") is True, "completed task did not survive restart")
        check(task.get("artifact_status") == "stored" and task.get("artifact_durable") is True
              and task.get("download_available") is True, "durable artifact is not available after restart")
        self.check_company_history(job_id, baseline["company_names"])
        before = Path(baseline.get("evidence_before", ""))
        check(before.is_file(), "restart verification requires the preserved before.xlsx bytes")
        original = before.read_bytes()
        check(xlsx_fingerprint(original)["sha256"] == baseline["sha256"], "saved baseline bytes changed")
        self.capture_artifact("before", original, baseline)
        check(self.secondary_base and self.secondary_base != self.base,
              "restart acceptance requires two distinct API bases")
        for index, base in enumerate((self.base, self.secondary_base)):
            data = self.api("GET", f"/jobs/{job_id}/result", base=base).content
            fingerprint = xlsx_fingerprint(data)
            self.capture_artifact("after" if index == 0 else "after-secondary", data, fingerprint)
            check(all(fingerprint[key] == baseline.get(key) for key in ("sha256", "size_bytes", "zip_members")),
                  "downloaded artifact changed after restart")
        self.checkpoint("restart_bytes_match", job_id=job_id, sha256=fingerprint["sha256"],
                        size_bytes=fingerprint["size_bytes"], artifact_durable=True)
        self.check_ownership(job_id, mutations=False)
        self.check_rls(job_id, mutations=False)
        self.check_storage_private(job_id, fingerprint)
        print("PASS restart: historical company name and durable XLSX hash/ZIP match; owner isolation holds",
              flush=True)

    def check_watchlists(self, *, initialize=True):
        if initialize:
            for name in ("alice", "bob"):
                for code in ("600519", "000001"):
                    self.api("DELETE", f"/me/watchlist/{code}", name, expected=(204,))
            self.api("PUT", "/me/watchlist/600519")
            self.api("PUT", "/me/watchlist/000001", "bob")
        alice = self.api("GET", "/me/watchlist").json()["items"]
        bob = self.api("GET", "/me/watchlist", "bob").json()["items"]
        check({row["code"] for row in alice} == {"600519"}, "Alice watchlist isolation failed")
        check({row["code"] for row in bob} == {"000001"}, "Bob watchlist isolation failed")
        self.checkpoint("existing_watchlist_rows_confirmed")
        print("PASS watchlists: existing canonical rows and account isolation confirmed", flush=True)

    def check_rls(self, job_id, *, mutations=True):
        owner = self.state["accounts"]["alice"]["id"]
        auth = {name: {"apikey": self.public_key, **self.headers(name)} for name in ("alice", "bob")}
        jobs = f"{self.supabase}/rest/v1/workbench_jobs"
        job_query = {"id": f"eq.{job_id}", "select": "id,user_id,status,spec"}
        own = request("GET", jobs, headers=auth["alice"], actor="alice", params=job_query).json()
        check(len(own) == 1 and own[0].get("id") == job_id and own[0].get("user_id") == owner,
              "RLS owner control must find the existing source task")
        self.checkpoint("rls_existing_owner_job", job_id=job_id)
        foreign = request("GET", jobs, headers=auth["bob"], actor="bob", params=job_query).json()
        check(foreign == [], "RLS exposed the proven existing owner task to the other user")
        self.checkpoint("rls_other_user_same_job_empty", job_id=job_id)
        watchlist = f"{self.supabase}/rest/v1/workbench_watchlist"
        watch_query = {"user_id": f"eq.{owner}", "code": "eq.600519", "select": "code,user_id,name"}
        own_stock = request("GET", watchlist, headers=auth["alice"], actor="alice", params=watch_query).json()
        check(len(own_stock) == 1 and own_stock[0].get("user_id") == owner and own_stock[0].get("code") == "600519",
              "RLS owner control must find the existing watchlist row")
        other_stock = request("GET", watchlist, headers=auth["bob"], actor="bob", params=watch_query).json()
        check(other_stock == [], "RLS exposed the proven existing owner watchlist row")
        for url in (jobs, watchlist):
            request("GET", url, headers={"apikey": self.public_key}, expected=(401, 403))
        request("GET", jobs, headers=auth["alice"], actor="alice",
                params={"id": f"eq.{job_id}", "select": "artifact"}, expected=(403,))
        if mutations:
            request("PATCH", jobs, headers=auth["alice"], actor="alice",
                    params={"id": f"eq.{job_id}"}, json={"status": "done"}, expected=(401, 403))
            request("DELETE", jobs, headers=auth["alice"], actor="alice",
                    params={"id": f"eq.{job_id}"}, expected=(401, 403))
            preserved = request("GET", jobs, headers=auth["alice"], actor="alice", params=job_query).json()
            check(len(preserved) == 1 and preserved[0].get("id") == job_id
                  and preserved[0].get("user_id") == owner, "browser DELETE probe removed the source row")
            self.checkpoint("browser_delete_denied_source_retained", job_id=job_id)
        print("PASS database RLS: owner sees an existing row; other user cannot read that exact row", flush=True)

    def run(self):
        self.prepare_accounts()
        request("GET", self.base + "/me/jobs", expected=(401, 403))
        self.check_watchlists(initialize=not (self.args.verify_restart or self.args.verify_history_actions))
        if self.args.skip_job:
            print("SKIP analysis/result/restart acceptance (explicit --skip-job)", flush=True)
            return
        if self.args.verify_restart:
            self.verify_restart()
            return
        if self.args.verify_history_actions:
            self.verify_history_actions()
            return
        matches = request("GET", self.base + "/stocks", params={"q": self.args.code}).json()["items"]
        selected = next((item for item in matches if item["code"] == self.args.code), None)
        check(selected is not None and selected.get("supported") and selected.get("name"),
              "selected company is not available for the live acceptance task")
        company_names = {self.args.code: selected["name"]}
        created = self.api("POST", "/jobs", json={"company_codes": [self.args.code], "years": [self.args.year],
                                                  "financial_data_source": "none"}).json()
        job_id = created["job_id"]
        self.state["last_job_id"] = job_id
        self.save()
        self.check_company_history(job_id, company_names)
        if self.args.stop_after_create:
            print("STOP task created; no completed durable artifact baseline recorded for --verify-restart", flush=True)
            return
        _, data, fingerprint = self.wait_for_artifact(job_id, company_names)
        before = self.capture_artifact("before", data, fingerprint)
        self.state.setdefault("artifacts", {})[job_id] = {
            **fingerprint, "owner_id": self.state["accounts"]["alice"]["id"], "company_names": company_names,
            "evidence_before": before,
        }
        self.save()
        self.check_ownership(job_id)
        self.check_rls(job_id)
        self.check_storage_private(job_id, fingerprint)
        preserved = self.api("GET", f"/jobs/{job_id}/result").content
        check(xlsx_fingerprint(preserved)["sha256"] == fingerprint["sha256"],
              "negative isolation checks changed the source attachment")
        self.capture_artifact("after-isolation", preserved, fingerprint)
        print("PASS real analysis, existing-row isolation and private durable XLSX; exact baseline saved", flush=True)

    def wait_for_artifact(self, job_id, company_names):
        deadline = time.monotonic() + self.args.wait_seconds
        last = None
        while time.monotonic() < deadline:
            task = self.api("GET", f"/jobs/{job_id}").json()
            progress = task["progress"]
            view = (task["status"], progress["done"], progress["total"])
            if view != last:
                print(f"TASK status={view[0]} processed={view[1]}/{view[2]}", flush=True)
                last = view
            if task["status"] in TERMINAL:
                check(task["status"] == "done", "real pipeline did not complete successfully; inspect task in UI")
                if not task["history_saved"]:
                    # Worker completion can be observed while the terminal
                    # database write is in flight. Keep polling (GET retries a
                    # failed save) and require saved=true before declaring PASS.
                    time.sleep(1)
                    continue
                check(task.get("artifact_status") not in {"failed", "missing"}, "artifact persistence failed")
                if task.get("artifact_status") != "stored" or not task.get("artifact_durable"):
                    time.sleep(1)
                    continue
                check(task["rows"] > 0 and task["download_available"], "real pipeline returned no downloadable rows")
                data = self.api("GET", f"/jobs/{job_id}/result").content
                fingerprint = xlsx_fingerprint(data)
                self.check_company_history(job_id, company_names)
                self.checkpoint("durable_download_completed", job_id=job_id, sha256=fingerprint["sha256"],
                                size_bytes=fingerprint["size_bytes"], artifact_durable=True)
                return task, data, fingerprint
            time.sleep(1)
        raise SmokeFailure("task or terminal history still pending after wait limit; no completion claim made")

    def verify_history_actions(self):
        source_id = self.state.get("last_job_id")
        baseline = self.state.get("artifacts", {}).get(source_id)
        check(bool(source_id) and isinstance(baseline, dict), "history actions require a completed source baseline")
        prior = self.state.get("history_actions")
        check(not prior or prior.get("completed"),
              "an earlier history-action attempt needs review; no new task created")
        source = self.api("GET", f"/jobs/{source_id}").json()
        check(source.get("id") == source_id and source.get("status") == "done"
              and source.get("artifact_durable") and source.get("can_rerun")
              and not source.get("deletion_pending"), "source history is not safely rerunnable")
        before = self.api("GET", f"/jobs/{source_id}/result").content
        original = xlsx_fingerprint(before)
        check(original["sha256"] == baseline["sha256"], "source artifact differs from the saved baseline")
        self.capture_artifact("before", before, original)
        self.check_ownership(source_id)
        self.check_rls(source_id)
        created = self.api("POST", f"/jobs/{source_id}/rerun").json()
        child_id = created.get("job_id", "")
        check(isinstance(child_id, str) and JOB_ID.fullmatch(child_id) and child_id != source_id,
              "rerun did not create a distinct task; source deletion is forbidden")
        self.state["history_actions"] = {"source_job_id": source_id, "child_job_id": child_id, "completed": False}
        self.save()
        self.checkpoint("rerun_created_distinct_task", source_job_id=source_id, child_job_id=child_id)
        child = self.api("GET", f"/jobs/{child_id}").json()
        fields = ("company_codes", "years", "report_types", "financial_data_source", "financial_data_csv",
                  "delete_pdf", "save_parsed_text")
        check(all(child.get("spec", {}).get(key) == source["spec"].get(key) for key in fields),
              "rerun changed the persisted analysis parameters")
        _, rerun_bytes, rerun_fingerprint = self.wait_for_artifact(child_id, baseline["company_names"])
        self.capture_artifact("rerun", rerun_bytes, rerun_fingerprint)
        self.check_storage_private(child_id, rerun_fingerprint)
        owner = self.state["accounts"]["alice"]["id"]
        records = self.owned_records(owner, child_id)
        check(len(records) == 1 and records[0].get("id") == child_id, "rerun database control row is missing")
        child_key = artifact_key(records[0], owner)
        self.api("DELETE", f"/jobs/{child_id}", expected=(204,))
        for base in (self.base, self.secondary_base):
            self.api("GET", f"/jobs/{child_id}", expected=(404,), base=base)
            self.api("GET", f"/jobs/{child_id}/result", expected=(404,), base=base)
        check(self.owned_records(owner, child_id) == [], "deleted rerun database row still exists")
        missing = request("GET", f"{self.supabase}/storage/v1/object/{ARTIFACT_BUCKET}/{child_key}",
                          params={"cacheNonce": uuid4().hex},
                          headers=self.admin, actor="admin", expected=(400, 404)).json()
        no_object = missing.get("code") == "NoSuchKey" or missing.get("error") == "NoSuchKey" or (
            str(missing.get("statusCode")) == "404" and missing.get("message") == "Object not found")
        check(no_object, "storage response does not prove the deleted rerun object is absent")
        request("GET", f"{self.supabase}/storage/v1/bucket/{ARTIFACT_BUCKET}", headers=self.admin, actor="admin")
        for index, base in enumerate((self.base, self.secondary_base)):
            preserved = self.api("GET", f"/jobs/{source_id}", base=base).json()
            check(preserved.get("id") == source_id and preserved.get("spec") == source["spec"],
                  "rerun/delete changed the source history")
            after = self.api("GET", f"/jobs/{source_id}/result", base=base).content
            fingerprint = xlsx_fingerprint(after)
            self.capture_artifact("after" if index == 0 else "after-secondary", after, fingerprint)
            check(fingerprint == original, "rerun/delete damaged the preserved source attachment")
        self.state["history_actions"]["completed"] = True
        self.save()
        self.checkpoint("rerun_deleted_source_preserved", source_job_id=source_id, child_job_id=child_id,
                        sha256=original["sha256"], size_bytes=original["size_bytes"])
        print("PASS history actions: distinct rerun, same parameters, child removed from API/DB/Storage, source intact",
              flush=True)

    def cleanup(self):
        candidates = []
        for name, account in self.state["accounts"].items():
            if not account.get("id") or account.get("deleted"):
                continue
            current = request("GET", f"{self.supabase}/auth/v1/admin/users/{account['id']}",
                              headers=self.admin, actor="admin").json()
            metadata = current.get("app_metadata", {})
            check(metadata.get("qa_creator") == MARKER
                  and metadata.get("qa_fixture") == self.state["fixture_id"]
                  and current["email"] == account["email"], "refusing cleanup of a non-fixture user")
            records = self.owned_records(account["id"])
            check(all(row.get("status") in TERMINAL and row.get("artifact_status") != "pending" for row in records),
                  "refusing cleanup while fixture tasks/uploads can still create objects")
            keys = [artifact_key(row, account["id"]) for row in records if row.get("artifact") is not None]
            candidates.append((name, account, sorted(set(keys))))
        # Validate all fixture identities and keys before the first mutation.
        for name, account, keys in candidates:
            self.sign_in(name)
            request("POST", f"{self.supabase}/auth/v1/logout?scope=global", expected=(200, 204),
                    headers={"apikey": self.public_key, **self.headers(name)}, actor=name)
            for key in keys:
                request("DELETE", f"{self.supabase}/storage/v1/object/{ARTIFACT_BUCKET}",
                        expected=(200, 204), headers=self.admin, actor="admin", json={"prefixes": [key]})
            remaining = request("POST", f"{self.supabase}/storage/v1/object/list/{ARTIFACT_BUCKET}",
                                headers=self.admin, actor="admin",
                                json={"prefix": account["id"] + "/", "limit": 1}).json()
            check(remaining == [], "fixture Storage prefix still contains unknown objects; user preserved for review")
            request("DELETE", f"{self.supabase}/auth/v1/admin/users/{account['id']}",
                    expected=(200, 204), headers=self.admin, actor="admin")
            account["deleted"] = True
            account.pop("password", None)
            self.save()
        self.args.accounts_file.unlink()
        print("PASS QA cleanup: exact artifact objects removed, owner prefix empty, fixture users/rows removed",
              flush=True)


def main():
    global EVIDENCE
    EVIDENCE = None
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-base", default="http://127.0.0.1:8000")
    parser.add_argument("--secondary-api-base", help="Second deployed route, e.g. the direct HF API")
    parser.add_argument("--release-url", default="https://app.rgt7611lab.dpdns.org/release.json")
    parser.add_argument("--evidence-dir", type=Path, default=Path("build/qa-evidence"))
    parser.add_argument("--env-file", type=Path, default=Path(".env.local"))
    parser.add_argument("--accounts-file", type=Path, default=Path(".env.qa-history-actions.json"))
    parser.add_argument("--code", default="600519")
    parser.add_argument("--year", type=int, default=2023)
    parser.add_argument("--wait-seconds", type=int, default=600)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--skip-job", action="store_true")
    mode.add_argument("--stop-after-create", action="store_true")
    mode.add_argument("--verify-restart", action="store_true")
    mode.add_argument("--verify-history-actions", action="store_true")
    mode.add_argument("--cleanup", action="store_true")
    args = parser.parse_args()
    try:
        smoke = Smoke(args)
        smoke.start_evidence()
        smoke.cleanup() if args.cleanup else smoke.run()
    except SmokeFailure as error:
        if EVIDENCE:
            EVIDENCE.finish(False, type(error).__name__)
        print(f"FAIL {error}", flush=True)
        return 1
    except Exception as error:
        if EVIDENCE:
            EVIDENCE.finish(False, type(error).__name__)
        print(f"FAIL configuration/response format ({type(error).__name__}); credentials suppressed", flush=True)
        return 1
    if EVIDENCE:
        EVIDENCE.finish(True)
        print(f"Evidence saved: {EVIDENCE.directory}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
