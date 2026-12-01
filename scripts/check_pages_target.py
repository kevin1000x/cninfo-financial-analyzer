"""Read-only check that the existing Pages project cannot be overwritten by old Git builds."""
import json
import os
from urllib.request import Request, urlopen

PROJECT = "cninfo-analyzer-web"
DOMAIN = "app.rgt7611lab.dpdns.org"


def validate_project(project):
    if project.get("name") != PROJECT or DOMAIN not in project.get("domains", []):
        raise ValueError("Pages project/canonical domain differs from the existing production target")
    if project.get("production_branch") != "main":
        raise ValueError("Existing Pages production branch must remain main")
    source = (project.get("source") or {}).get("config", {})
    if source.get("production_deployments_enabled") is not False:
        raise ValueError("Disable the old repository's automatic production builds before publishing the monorepo")
    if source.get("preview_deployment_setting") != "none":
        raise ValueError("Disable old repository preview builds before publishing the monorepo")
    return {"project": PROJECT, "canonical_domain": DOMAIN,
            "old_git_production_builds": "disabled", "old_git_preview_builds": "disabled"}


def main():
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "")
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
    if not token or not account:
        raise SystemExit("CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID are required; no credentials printed")
    try:
        request = Request(f"https://api.cloudflare.com/client/v4/accounts/{account}/pages/projects/{PROJECT}",
                          headers={"Authorization": "Bearer " + token})
        with urlopen(request, timeout=25) as response:
            result = json.load(response)
        if not result.get("success"):
            raise ValueError("Cloudflare project read was unsuccessful")
        print(json.dumps(validate_project(result["result"]), indent=2))
    except ValueError as error:
        raise SystemExit(str(error))
    except Exception as error:
        raise SystemExit(f"Pages check stopped: {type(error).__name__}; response/credential values withheld")


if __name__ == "__main__":
    main()
