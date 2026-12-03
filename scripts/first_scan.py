"""Start or find a first scan in the private runner repository."""

from __future__ import annotations

import argparse
import re
import sys
import time

from setup_common import STATE_PATH, SetupError, gh_api, load_state, require_tools

WORKFLOW = "first-scan.yml"


def runner_status(repo: str) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo):
        raise SetupError("provide the private runner as OWNER/REPO")
    status, info = gh_api("GET", f"/repos/{repo}")
    if status or not isinstance(info, dict):
        raise SetupError(f"could not read the private runner {repo}")
    if not info.get("private") or not info.get("default_branch"):
        raise SetupError(f"{repo} must be an existing private runner with a default branch")
    return info


def find_runs(repo: str) -> list[dict]:
    status, data = gh_api("GET", f"/repos/{repo}/actions/workflows/{WORKFLOW}/runs?per_page=50")
    if status:
        if "HTTP 404" in str(data):
            raise SetupError(f"first scan workflow is missing in {repo}. Run make update-runner and merge its PR.")
        raise SetupError(f"could not read first scan runs for {repo}")
    return data["workflow_runs"]


def start_first_scan(repo: str, *, installation_id: str = "", target: str = "", offer: bool = False) -> None:
    if target and not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", target):
        raise SetupError("provide the target as OWNER/REPO")
    info = runner_status(repo)
    title = f"First scan · {target or installation_id or 'all installed repositories'}"
    runs = find_runs(repo)
    existing = next((row for row in runs if row["status"] != "completed"), None)
    if not existing and offer:
        existing = next((row for row in runs if row["display_title"] == title), None)
    if existing:
        print(f"First scan run: {existing['html_url']}")
        if target and existing["display_title"] != title:
            print("A first scan is already queued or running. Retry this target after it finishes.")
        return

    if offer:
        print("A first scan covers the repositories included in this App installation. Normal PR scans already work.")
        if input("Start the first scan now? [y/N] ").strip().lower() not in ("y", "yes"):
            print("To start the first scan later, run: make first-scan")
            return

    status, data = gh_api("POST", f"/repos/{repo}/actions/workflows/{WORKFLOW}/dispatches", {
        "ref": info["default_branch"], "inputs": {"installation_id": installation_id, "target": target},
    })
    if status:
        raise SetupError(f"GitHub could not queue the first scan for {repo}: {data}")
    url = data.get("html_url") if isinstance(data, dict) else None
    if not url:
        prior_ids = {row["id"] for row in runs}
        for _ in range(3):
            time.sleep(1)
            try:
                pending = find_runs(repo)
            except SetupError:
                break
            url = next((row["html_url"] for row in pending
                        if row["id"] not in prior_ids and row["display_title"] == title), None)
            if url:
                break
    print(f"First scan queued: {url or f'https://github.com/{repo}/actions/workflows/{WORKFLOW}'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", metavar="OWNER/RUNNER", help="Override the runner saved by bootstrap")
    parser.add_argument("--target", metavar="OWNER/REPO", default="", help="Scan only this repository")
    args = parser.parse_args()
    require_tools(["gh"])
    if args.repo:
        repo = args.repo
    elif STATE_PATH.is_file():
        state = load_state()
        repo = f"{state['owner']}/{state['runner_repo']}"
    else:
        status, user = gh_api("GET", "/user")
        if status:
            raise SetupError("sign in with gh auth login before starting a first scan")
        repo = f"{user['login']}/osv-pulse-runner"
    start_first_scan(repo, target=args.target.strip())


if __name__ == "__main__":
    try:
        main()
    except (SetupError, OSError, KeyError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
