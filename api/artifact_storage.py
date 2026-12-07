"""Immutable, private XLSX objects. Only the authenticated API serves bytes."""

from __future__ import annotations

import hashlib
from io import BytesIO
from pathlib import Path
import re
from uuid import UUID, uuid4
from zipfile import BadZipFile, ZipFile

import requests

from .http_client import HTTP_TIMEOUT, http_request
from .workbench_store import now_iso, store_config


BUCKET = "workbench-results"
MAX_BYTES = 20 * 1024 * 1024
CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class ArtifactUnavailable(RuntimeError):
    def __init__(self):
        super().__init__("附件存储暂不可用，请稍后重试。")


class ArtifactMissing(RuntimeError):
    def __init__(self):
        super().__init__("此任务的结果附件已不存在，请重新分析。")


class InvalidArtifact(RuntimeError):
    def __init__(self):
        super().__init__("结果附件格式无效或超过 20 MiB，未能持久保存。")


def object_key(owner: str, job_id: str, digest: str) -> str:
    if str(UUID(owner)) != owner or not re.fullmatch(r"[0-9a-f]{32}", job_id):
        raise ArtifactUnavailable()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ArtifactUnavailable()
    return f"{owner}/{job_id}/{digest}.xlsx"


def validate_metadata(metadata: dict, owner: str, job_id: str) -> dict:
    try:
        valid = (
            metadata["bucket"] == BUCKET
            and metadata["key"] == object_key(owner, job_id, metadata["sha256"])
            and type(metadata["size_bytes"]) is int and 0 < metadata["size_bytes"] <= MAX_BYTES
            and metadata["content_type"] == CONTENT_TYPE
            and metadata["filename"] == f"result-{job_id}.xlsx"
        )
    except (ValueError, TypeError, KeyError, AttributeError):
        raise ArtifactUnavailable() from None
    if not valid:
        raise ArtifactUnavailable()
    return metadata


def prepare_file(path: str, owner: str, job_id: str) -> tuple[dict, bytes]:
    try:
        with Path(path).open("rb") as stream:
            data = stream.read(MAX_BYTES + 1)
    except OSError:
        raise ArtifactMissing() from None
    if not 0 < len(data) <= MAX_BYTES:
        raise InvalidArtifact()
    try:
        with ZipFile(BytesIO(data)) as archive:
            if not {"[Content_Types].xml", "xl/workbook.xml"} <= set(archive.namelist()):
                raise InvalidArtifact()
    except BadZipFile:
        raise InvalidArtifact() from None
    digest = hashlib.sha256(data).hexdigest()
    return {
        "bucket": BUCKET, "key": object_key(owner, job_id, digest), "sha256": digest,
        "size_bytes": len(data), "content_type": CONTENT_TYPE, "filename": f"result-{job_id}.xlsx",
        "uploaded_at": now_iso(),
    }, data


def public_artifact(record: dict, *, committed=True) -> dict:
    metadata = record.get("artifact")
    state = record.get("artifact_status", "none")
    durable = bool(committed and state == "stored" and metadata)
    if state == "stored" and not committed:
        state = "pending"
    return {
        "artifact_status": state, "artifact_error": record.get("artifact_error"),
        "artifact_durable": durable,
        "artifact": {key: metadata[key] for key in ("filename", "size_bytes", "sha256", "content_type")}
        if metadata else None,
    }


class SupabaseArtifactStorage:
    def __init__(self, url: str, key: str):
        self.url = url.rstrip("/")
        self._key = key

    def _request(self, method, metadata, **kwargs):
        headers = {"apikey": self._key}
        if not self._key.startswith("sb_secret_"):
            headers["Authorization"] = f"Bearer {self._key}"
        if method == "POST":
            headers.update({"Content-Type": CONTENT_TYPE, "x-upsert": "false"})
        suffix = "" if method == "DELETE" else "/" + metadata["key"]
        try:
            return http_request(method, f"{self.url}/storage/v1/object/{BUCKET}{suffix}",
                                headers=headers, timeout=HTTP_TIMEOUT, allow_redirects=False, **kwargs)
        except requests.RequestException:
            raise ArtifactUnavailable() from None

    @staticmethod
    def _error_code(response):
        try:
            body = response.json()
            code = body.get("code") or body.get("error")
            # Legacy Storage wraps a missing object as HTTP 400, statusCode 404.
            if (str(body.get("statusCode")) == "404" and body.get("message") == "Object not found"):
                return "NoSuchKey"
            return code
        except (ValueError, AttributeError):
            return None

    def upload(self, metadata: dict, data: bytes, owner: str, job_id: str) -> None:
        validate_metadata(metadata, owner, job_id)
        if len(data) != metadata["size_bytes"] or hashlib.sha256(data).hexdigest() != metadata["sha256"]:
            raise InvalidArtifact()
        response = self._request("POST", metadata, data=data)
        try:
            if response.status_code not in {200, 201} and not (
                response.status_code in {400, 409}
                and self._error_code(response) in {"Duplicate", "ResourceAlreadyExists"}
            ):
                raise ArtifactUnavailable()
        finally:
            response.close()
        # Verify the stored bytes, including after an ambiguous earlier upload.
        self.download(metadata, owner, job_id)

    def download(self, metadata: dict, owner: str, job_id: str, *, fresh: bool = False) -> bytes:
        validate_metadata(metadata, owner, job_id)
        options = {"params": {"cacheNonce": uuid4().hex}} if fresh else {}
        response = self._request("GET", metadata, stream=True, **options)
        try:
            if response.status_code != 200:
                if response.status_code in {400, 404} and self._error_code(response) == "NoSuchKey":
                    raise ArtifactMissing()
                # Missing bucket, bad credentials and upstream outages are not
                # evidence that this particular object has been deleted.
                raise ArtifactUnavailable()
            data = bytearray()
            for chunk in response.iter_content(chunk_size=64 * 1024):
                data.extend(chunk)
                if len(data) > metadata["size_bytes"] or len(data) > MAX_BYTES:
                    raise ArtifactUnavailable()
            if len(data) != metadata["size_bytes"] or hashlib.sha256(data).hexdigest() != metadata["sha256"]:
                raise ArtifactUnavailable()
            return bytes(data)
        except requests.RequestException:
            raise ArtifactUnavailable() from None
        finally:
            response.close()

    def delete(self, metadata: dict, owner: str, job_id: str) -> None:
        validate_metadata(metadata, owner, job_id)
        response = self._request("DELETE", metadata, json={"prefixes": [metadata["key"]]})
        try:
            if response.status_code not in {200, 204} and not (
                response.status_code in {400, 404} and self._error_code(response) == "NoSuchKey"
            ):
                raise ArtifactUnavailable()
        finally:
            response.close()
        # A successful delete response alone is not sufficient evidence. This
        # also makes retry after an ambiguous timeout safe and idempotent.
        # Bypass CDN bytes that can remain cached after the object is deleted.
        try:
            self.download(metadata, owner, job_id, fresh=True)
        except ArtifactMissing:
            return
        raise ArtifactUnavailable()


def get_artifact_storage() -> SupabaseArtifactStorage:
    return SupabaseArtifactStorage(*store_config())
