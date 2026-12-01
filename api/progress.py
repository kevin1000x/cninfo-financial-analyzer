"""Structured report progress; percentages only count actual terminal reports."""

from copy import deepcopy


def initial_progress(spec) -> dict:
    items = [{"code": code, "year": year, "report_type": report_type,
              "status": "pending", "stage": "waiting"}
             for code in dict.fromkeys(spec.company_codes)
             for year in dict.fromkeys(spec.years)
             for report_type in dict.fromkeys(spec.report_types)]
    return {"done": 0, "total": len(items), "succeeded": 0, "failed": 0, "items": items}


def apply_report(progress: dict, report: dict) -> dict:
    result = deepcopy(progress)
    for item in result["items"]:
        if all(item[key] == report.get(key) for key in ("code", "year", "report_type")):
            # Ignore unknown/late reports; a finished item never becomes running.
            if item["status"] in {"done", "error", "skipped"}:
                break
            if report.get("status") not in {"running", "done", "error", "skipped"}:
                break
            item.update({key: report[key] for key in ("status", "stage", "error") if key in report})
            break
    result["succeeded"] = sum(item["status"] == "done" for item in result["items"])
    result["failed"] = sum(item["status"] == "error" for item in result["items"])
    result["done"] = sum(item["status"] in {"done", "error", "skipped"} for item in result["items"])
    return result


def interrupted_progress(progress: dict) -> dict:
    result = deepcopy(progress)
    for item in result.get("items", []):
        if item["status"] in {"pending", "running"}:
            item["stage"] = "interrupted"
    return result
