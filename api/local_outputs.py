"""Delete only one job's dedicated output directory, never shared caches."""

from pathlib import Path
import re
import shutil

import yaml

from .workbench_store import StoreUnavailable


def cleanup_job_outputs(job_id: str, result_path: str | None = None) -> None:
    if not re.fullmatch(r"[0-9a-f]{32}", job_id):
        raise StoreUnavailable()
    try:
        config_path = Path("config.yaml")
        config = yaml.safe_load(config_path.read_text()) if config_path.is_file() else {}
        root = Path((config or {}).get("output", {}).get("results_path", "data/results")).resolve()
        jobs_root = root / "jobs"
        target = jobs_root / job_id
        # Resolving a symlink must never expand cleanup outside this exact job.
        if jobs_root.is_symlink() or target.is_symlink() or target.resolve() != target:
            raise StoreUnavailable()
        if result_path and Path(result_path).resolve().parent != target:
            raise StoreUnavailable()
        if target.exists():
            shutil.rmtree(target)
    except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError):
        raise StoreUnavailable() from None
