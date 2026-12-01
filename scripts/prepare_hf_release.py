#!/usr/bin/env python3
"""Prepare or verify a local HF runtime snapshot. Never uploads or changes a repo."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile


SPACE = "RGT07/cninfo-financial-analyzer"
ROOT = Path(__file__).resolve().parents[1]
COPY_CONTRACT = {
    "requirements.txt": ".",
    "src": "./src/",
    "api": "./api/",
    "config.yaml": "./",
    "examples": "./examples/",
    "data/dictionaries": "./data/dictionaries/",
    "build/finaudit": "/app/finaudit/",
    "release-lock.json": "/app/release-lock.json",
    "deploy/verify_finaudit_payload.py": "/tmp/verify_finaudit_payload.py",
}
DICT_FILES = {"NOTICE.md", "cn_financial_sentiment.txt"}
EXAMPLE_FILES = {"cn_financial_sentiment.txt", "company_list.csv", "financial_data.csv", "full_analysis_example.py"}
FORBIDDEN_PARTS = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".planning"}
KEY_PATTERNS = {
    "private-key": re.compile(r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----"),
    "provider-token": re.compile(r"\b(?:hf_[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sb_secret_[A-Za-z0-9_-]{15,}|sk-(?:proj-)?[A-Za-z0-9_-]{20,})"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{15,}"),
    "aws-key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def docker_sources(source: Path) -> dict[str, str]:
    found = {}
    for line in (source / "Dockerfile").read_text().splitlines():
        if line.strip().startswith("COPY "):
            parts = shlex.split(line)
            if len(parts) != 3 or parts[1].startswith("--"):
                raise ValueError("Unreviewed Docker COPY syntax")
            found[parts[1].rstrip("/")] = parts[2]
    if found != COPY_CONTRACT:
        raise ValueError("Docker COPY contract changed; review the allowlist before staging")
    return found


def verify_finaudit(source: Path) -> None:
    script = source / "deploy/verify_finaudit_payload.py"
    # Execute the reviewed checker without importlib's bytecode cache writes.
    # Validation must never add __pycache__ to the directory being validated.
    namespace = {"__name__": "release_payload_validator"}
    exec(compile(script.read_bytes(), str(script), "exec"), namespace)
    namespace["verify"](source / "build/finaudit", source / "release-lock.json")


def metadata(readme: Path) -> str:
    text = readme.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise ValueError("Pinned Space README has no YAML frontmatter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise ValueError("Unterminated Space README metadata")
    block = text[:end + 5]
    for expected in (
        "sdk: docker", "app_port: 7860", "license: other",
        "license_name: jiang-2020-academic-citation",
        "license_link: https://github.com/MengLingchao/Chinese_financial_sentiment_dictionary/",
    ):
        if expected not in block.splitlines():
            raise ValueError("Pinned Space metadata differs from reviewed deployment contract")
    return block


def select_files(source: Path) -> list[str]:
    selected = {"Dockerfile", ".dockerignore", "LICENSE"}
    for item in COPY_CONTRACT:
        path = source / item
        if path.is_symlink():
            raise ValueError(f"Symlink is not allowed: {item}")
        if path.is_file():
            selected.add(item)
        elif item in {"src", "api"}:
            selected.update(p.relative_to(source).as_posix() for p in path.rglob("*.py") if "__pycache__" not in p.parts)
        elif item == "data/dictionaries":
            selected.update(f"{item}/{name}" for name in DICT_FILES)
        elif item == "examples":
            selected.update(f"{item}/{name}" for name in EXAMPLE_FILES)
        elif item == "build/finaudit":
            manifest = json.loads((path / "payload-manifest.json").read_text())
            selected.update(f"{item}/{name}" for name in manifest["files"])
            selected.add(f"{item}/payload-manifest.json")
        else:
            raise ValueError(f"Missing runtime target: {item}")
    for name in selected:
        path = source / name
        if not path.is_file() or path.is_symlink() or ".." in Path(name).parts:
            raise ValueError(f"Invalid source file: {name}")
    return sorted(selected)


def scan(stage: Path) -> list[dict[str, str]]:
    findings = []
    local_user = re.escape(Path.home().name)
    local_path = re.compile(r"(?:/Users/|/home/|[A-Za-z]:[/\\]Users[/\\])" + local_user + r"(?:[/\\]|\b)")
    for path in sorted(p for p in stage.rglob("*") if p.is_file()):
        name = path.relative_to(stage).as_posix()
        if path.is_symlink() or set(path.parts) & FORBIDDEN_PARTS or path.name.startswith(".env") or "cookies" in path.name.lower():
            findings.append({"file": name, "kind": "forbidden-path"})
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            findings.append({"file": name, "kind": "unexpected-binary"})
            continue
        if "\x00" in content:
            findings.append({"file": name, "kind": "binary-content"})
        if local_path.search(content):
            findings.append({"file": name, "kind": "local-account-path"})
        for kind, pattern in KEY_PATTERNS.items():
            if pattern.search(content):
                findings.append({"file": name, "kind": kind})
    return findings


def validate(stage: Path, manifest_path: Path, source: Path | None = None) -> dict:
    manifest = json.loads(manifest_path.read_text())
    actual = {p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()}
    if actual != set(manifest["files"]):
        raise ValueError("Stage file set changed after preparation")
    for name, expected in manifest["files"].items():
        path = stage / name
        if path.is_symlink() or digest(path) != expected["sha256"]:
            raise ValueError(f"Stage file changed: {name}")
    findings = scan(stage)
    if findings:
        raise ValueError("Safety scan findings (values withheld): " + json.dumps(findings))
    verify_finaudit(stage)
    docker_sources(stage)
    if source is not None:
        head = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
        dirty = subprocess.check_output(["git", "-C", str(source), "status", "--porcelain", "--untracked-files=no"], text=True).strip()
        if head != manifest["source_git_head"] or dirty:
            raise ValueError("Source commit or tracked worktree changed after preparation")
        for name, expected in manifest["source_files"].items():
            if not (source / name).is_file() or digest(source / name) != expected:
                raise ValueError(f"Source changed since preparation: {name}; prepare a new stage")
        if select_files(source) != sorted(manifest["source_files"]):
            raise ValueError("Runtime source file set changed; prepare a new stage")
    return manifest


def prepare(source: Path, output: Path, pinned_readme: Path, manifest_path: Path) -> dict:
    source, output = source.resolve(), output.resolve()
    if output.exists() or manifest_path.exists():
        raise ValueError("Output or manifest already exists; use new paths to preserve the reviewed snapshot")
    if output == source or output in source.parents:
        raise ValueError("Staging must not contain or replace the source repository")
    if source in output.parents and output.parent != source / "build":
        raise ValueError("In-repository staging must be a new direct child of build/")
    if output == manifest_path.resolve() or output in manifest_path.resolve().parents:
        raise ValueError("The local manifest must remain outside the upload directory")
    docker_sources(source)
    verify_finaudit(source)
    dirty = subprocess.check_output(["git", "-C", str(source), "status", "--porcelain", "--untracked-files=no"], text=True).strip()
    if dirty:
        raise ValueError("Commit tracked source changes before preparing a production release")
    names = select_files(source)
    tracked = set(subprocess.check_output(["git", "-C", str(source), "ls-files"], text=True).splitlines())
    if any(name not in tracked and not name.startswith("build/finaudit/") for name in names):
        raise ValueError("Runtime selection includes untracked source; review and commit it first")
    lock = json.loads((source / "release-lock.json").read_text())
    head = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    dirty = False
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".snapshot-", dir=output.parent) as temporary:
        stage = Path(temporary) / "stage"
        stage.mkdir()
        source_files = {}
        for name in names:
            destination = stage / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / name, destination)
            source_files[name] = digest(destination)
        readme = metadata(pinned_readme) + (
            "\n# CNINFO Workbench runtime\n\n"
            "Deployment snapshot for the existing CNINFO analyzer and FinAudit service.\n"
            "Runtime source and version pins are recorded in release-lock.json.\n\n"
            "The financial sentiment dictionary retains its upstream academic-citation license; "
            "see data/dictionaries/NOTICE.md. FinAudit source retains build/finaudit/LICENSE.\n"
        )
        (stage / "README.md").write_text(readme, encoding="utf-8", newline="\n")
        release = {"schema_version": 1, "source_repository": "kevin1000x/cninfo-financial-analyzer",
                   "source_commit": head, "finaudit_commit": lock["finaudit"]["commit"],
                   "frontend_upstream_commit": lock["frontend_base"]}
        (stage / "release.json").write_text(json.dumps(release, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        findings = scan(stage)
        if findings:
            raise ValueError("Safety scan findings (values withheld): " + json.dumps(findings))
        verify_finaudit(stage)
        files = {p.relative_to(stage).as_posix(): {"sha256": digest(p), "bytes": p.stat().st_size}
                 for p in sorted(stage.rglob("*")) if p.is_file()}
        manifest = {
            "schema_version": 1,
            "space": SPACE,
            "source_git_head": head,
            "source_worktree_dirty": dirty,
            "release_lock": lock,
            "docker_copy_contract": COPY_CONTRACT,
            "pinned_space_readme_sha256": digest(pinned_readme),
            "files": files,
            "source_files": source_files,
            "safety_scan": {"findings": [], "method": "explicit runtime file allowlist plus key-shape and local-path scan"},
        }
        stage.rename(output)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--space-readme", type=Path, default=ROOT / "runtime/hf-space.README.md")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    try:
        if args.verify:
            manifest = validate(args.output, args.manifest, args.source)
        else:
            if args.source is None or args.space_readme is None:
                parser.error("preparation requires --source and --space-readme")
            manifest = prepare(args.source, args.output, args.space_readme, args.manifest)
        print(json.dumps({"files": len(manifest["files"]),
                          "bytes": sum(value["bytes"] for value in manifest["files"].values()),
                          "source_commit": manifest["source_git_head"],
                          "finaudit": manifest["release_lock"]["finaudit"]["commit"],
                          "scan_findings": 0}, ensure_ascii=False))
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Snapshot validation failed: {error}\n")


if __name__ == "__main__":
    main()
