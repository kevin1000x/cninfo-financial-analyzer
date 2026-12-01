"""Plan, publish or check an exact runtime snapshot in the existing HF Space.

Publication requires --apply-plan pointing to a previously generated plan.
This tool never changes Space settings/secrets and never deletes remote files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")

from prepare_hf_release import SPACE, validate  # noqa: E402


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def frontmatter(value):
    if not value.startswith("---\n") or "\n---\n" not in value[4:]:
        raise ValueError("Space README must contain reviewed YAML metadata")
    return value[:value.index("\n---\n", 4) + 5]


def remote_state(api):
    import httpx2
    from huggingface_hub import hf_hub_url
    api.auth_check(SPACE, repo_type="space", write=True)
    info = api.space_info(SPACE)
    variables = api.get_space_variables(SPACE)
    secrets = api.get_space_secrets(SPACE)
    values = {key: value.value for key, value in variables.items()}
    if values.get("AUTH_MODE") != "supabase" or values.get("REQUIRE_AUDIT") != "1":
        raise ValueError("Existing Space public auth/readiness mode differs from production contract")
    if not values.get("SUPABASE_URL") or not values.get("SUPABASE_PUBLISHABLE_KEY"):
        raise ValueError("Required existing Space public Supabase configuration is absent")
    if "FINAUDIT_API_TOKEN" not in secrets:
        raise ValueError("Required existing FinAudit service secret is absent")
    if not ({"SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_SECRET_KEY"} & set(secrets)):
        raise ValueError("The new persisted workbench requires a server-only Supabase secret before publication")
    response = httpx2.get(hf_hub_url(SPACE, "README.md", repo_type="space", revision=info.sha),
                          follow_redirects=True, timeout=25)
    response.raise_for_status()
    return {
        "parent_commit": info.sha,
        "configuration_fingerprint": digest({"variables": values, "secrets": {
            key: str(value.updated_at) for key, value in secrets.items()}}),
        "existing_variable_names": sorted(variables),
        "preserved_secret_names": sorted(secrets),
        "readme_metadata": frontmatter(response.text),
    }


def plan_release(api, stage, manifest):
    remote = remote_state(api)
    if frontmatter((stage / "README.md").read_text()) != remote.pop("readme_metadata"):
        raise ValueError("Live Space README metadata changed; review runtime/hf-space.README.md before release")
    return {"schema_version": 1, "space": SPACE, **remote,
            "source_commit": manifest["source_git_head"], "manifest_fingerprint": digest(manifest),
            "files": len(manifest["files"]), "bytes": sum(x["bytes"] for x in manifest["files"].values()),
            "remote_deletes": 0, "remote_settings_changes": 0}


def apply_release(api, stage, manifest, expected, receipt_path, operation):
    actual = plan_release(api, stage, manifest)
    if actual != expected:
        raise ValueError("Remote state or snapshot changed since the reviewed plan")
    operations = []
    for name, value in sorted(manifest["files"].items()):
        data = (stage / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != value["sha256"]:
            raise ValueError("Staged file changed before upload: " + name)
        operations.append(operation(path_in_repo=name, path_or_fileobj=data))
    receipt = {"space": SPACE, "source_commit": manifest["source_git_head"],
               "parent_commit": actual["parent_commit"], "status": "commit-attempted", "commit": None}
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n")
    result = api.create_commit(repo_id=SPACE, repo_type="space", revision="main",
                              parent_commit=actual["parent_commit"], operations=operations,
                              commit_message="Deploy CNINFO monorepo " + manifest["source_git_head"][:12],
                              commit_description="Pinned FinAudit " + manifest["release_lock"]["finaudit"]["commit"])
    receipt.update(commit=result.oid, status="committed-build-not-yet-verified")
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write-plan", type=Path)
    mode.add_argument("--apply-plan", type=Path)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    try:
        from huggingface_hub import HfApi, CommitOperationAdd
        manifest = validate(args.stage, args.manifest, args.source)
        api = HfApi()
        if args.write_plan:
            if args.write_plan.exists():
                raise ValueError("Plan destination exists; choose a new path")
            plan = plan_release(api, args.stage, manifest)
            args.write_plan.write_text(json.dumps(plan, indent=2) + "\n")
            print(json.dumps(plan, indent=2))
        else:
            if args.receipt is None or args.receipt.exists():
                raise ValueError("Apply requires a new --receipt path; never retry an uncertain commit blindly")
            result = apply_release(api, args.stage, manifest, json.loads(args.apply_plan.read_text()),
                                   args.receipt, CommitOperationAdd)
            print(json.dumps(result, indent=2))
    except ValueError as error:
        parser.exit(1, str(error) + "\n")
    except Exception as error:
        status = getattr(getattr(error, "response", None), "status_code", None)
        parser.exit(1, f"Release stopped: {type(error).__name__}; HTTP={status}; request/credential values withheld\n")


if __name__ == "__main__":
    main()
