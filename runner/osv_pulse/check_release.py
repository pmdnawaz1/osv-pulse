"""Open one issue per available osv-pulse release in an outdated runner."""

from __future__ import annotations

import json
import os
import subprocess
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .version import VERSION, stable_version

UPSTREAM = "pmdnawaz1/osv-pulse"


def gh(*args: str) -> str:
    result = subprocess.run(["gh", *args], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "GitHub CLI failed")
    return result.stdout.strip()


def latest_release() -> dict | None:
    request = Request(
        f"https://api.github.com/repos/{UPSTREAM}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "osv-pulse-release-check/1.0"},
    )
    try:
        with urlopen(request, timeout=15) as response:
            return json.load(response)
    except HTTPError as error:
        with error:
            if error.code == 404:
                return None
            raise


def deployed_worker_version(url: str) -> str | None:
    request = Request(f"{url.rstrip('/')}/health", headers={"User-Agent": "osv-pulse-release-check/1.0"})
    with urlopen(request, timeout=15) as response:
        data = json.load(response)
    if data.get("ok") is not True or data.get("service") != "osv-pulse":
        raise ValueError("Worker health endpoint did not identify itself as osv-pulse")
    return data.get("version")


def main() -> None:
    runner = os.environ["GITHUB_REPOSITORY"]
    release = latest_release()
    if not release:
        print("No stable upstream release published yet.")
        return
    tag = release["tag_name"]
    latest = stable_version(tag)
    worker_url = os.getenv("OSV_PULSE_WORKER_URL", "")
    runner_outdated = stable_version(VERSION) < latest
    worker_version = None
    worker_outdated = False
    if worker_url:
        try:
            worker_version = deployed_worker_version(worker_url)
            worker_outdated = worker_version is None or stable_version(worker_version) < latest
        except (URLError, TimeoutError, ValueError) as error:
            print(f"Could not check Worker version: {error}")
    if not (runner_outdated or worker_outdated):
        print(f"No outdated component detected for {tag}. Runner: {VERSION}.")
        return

    title = f"osv-pulse {tag} is available"
    issues = json.loads(gh("issue", "list", "-R", runner, "--state", "all", "--search", f'"{title}" in:title',
                           "--json", "title,url"))
    if any(issue["title"] == title for issue in issues):
        print(f"An update issue already exists for {tag}.")
        return

    steps = []
    if runner_outdated:
        steps.append(f"- Runner: `{VERSION}`. Check out source tag `{tag}`, run `make update-runner`, and merge the resulting PR.")
    if worker_outdated:
        installed = worker_version or "version unavailable"
        steps.append(f"- Worker: `{installed}`. Check out source tag `{tag}` and run `make deploy`.")
    body = f"[Release notes]({release['html_url']})\n\n" + "\n".join(steps)
    assignees = os.getenv("OSV_PULSE_UPDATE_ASSIGNEES", "").split()
    if not assignees:
        owner = runner.split("/")[0]
        eligible = subprocess.run(
            ["gh", "api", f"repos/{runner}/assignees/{owner}"], capture_output=True, check=False
        )
        if eligible.returncode == 0:
            assignees = [owner]
    assignment = [argument for assignee in assignees for argument in ("--assignee", assignee)]
    print(gh("issue", "create", "-R", runner, "--title", title, "--body", body, *assignment))


if __name__ == "__main__":
    main()
