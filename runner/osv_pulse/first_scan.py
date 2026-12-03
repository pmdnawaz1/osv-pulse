"""Run a bounded queue of baseline scans for a GitHub App installation."""

from __future__ import annotations

import base64
import csv
import json
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

from .app_auth import app_jwt
from .config import CONFIG_FILENAMES, ConfigError, load_config
from .github_client import GitHubClient
from .main import render_summary
from .report import render_csv
from .scanner import Scanner

CONCURRENT_SCANS = 3


def github_request(client: GitHubClient, method: str, path: str, payload=None):
    status, result = client.request(method, path, payload)
    if not 200 <= status < 300:
        detail = result.get("request_id", "") if isinstance(result, dict) else ""
        raise RuntimeError(f"GitHub request to {path} failed (HTTP {status}, request ID {detail or 'unavailable'}).")
    return result


@contextmanager
def installation_token(auth, installation: int, permissions: dict[str, str], repository_id: int | None = None):
    payload: dict = {"permissions": permissions}
    if repository_id is not None:
        payload["repository_ids"] = [repository_id]
    token = github_request(auth(), "POST", f"/app/installations/{installation}/access_tokens", payload)["token"]
    try:
        yield token
    finally:
        status, _ = GitHubClient(token).request("DELETE", "/installation/token")
        if not 200 <= status < 300:
            print(f"GitHub could not revoke a short-lived scan token (HTTP {status}).", flush=True)


def installed_repositories(auth, installation: int) -> list[dict]:
    repos = {}
    with installation_token(auth, installation, {"metadata": "read"}) as token:
        client = GitHubClient(token)
        for page in range(1, 10001):
            data = github_request(client, "GET", f"/installation/repositories?per_page=100&page={page}")
            rows = data["repositories"]
            repos.update((row["id"], row) for row in rows)
            if len(repos) >= data["total_count"] or len(rows) < 100:
                break
        else:
            raise RuntimeError("The installation repository list could not be fully read.")
    return sorted(repos.values(), key=lambda repo: repo["full_name"].casefold())


def scan_repository(repo: dict, auth, installation: int, output: Path, scanner_bin: str) -> dict:
    name = repo["full_name"]
    result = {"repository": name, "branch": repo.get("default_branch") or "", "commit": "", "findings": None}
    if repo.get("archived") or repo.get("disabled"):
        return {**result, "status": "skipped", "note": "Archived or disabled repository"}

    try:
        with tempfile.TemporaryDirectory(prefix="osv-baseline-") as temporary:
            target = Path(temporary) / "checkout"
            with installation_token(auth, installation, {"contents": "read"}, repo["id"]) as token:
                header = base64.b64encode(f"x-access-token:{token}".encode()).decode()
                git_env = {
                    **os.environ,
                    "GIT_TERMINAL_PROMPT": "0",
                    "GIT_CONFIG_COUNT": "1",
                    "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
                    "GIT_CONFIG_VALUE_0": f"Authorization: Basic {header}",
                }
                clone = subprocess.run(
                    ["git", "clone", "--quiet", "--depth=1", "--no-tags", "--",
                     f"https://github.com/{name}.git", str(target)],
                    env=git_env, capture_output=True, timeout=180,
                )
            if clone.returncode:
                raise RuntimeError("Could not check out the default branch.")
            head = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=target, capture_output=True, text=True)
            if head.returncode:
                return {**result, "status": "skipped", "note": "Empty repository"}
            result["commit"] = head.stdout.strip()
            if any((target / filename).is_symlink() for filename in CONFIG_FILENAMES):
                raise ConfigError("the scan policy must be a regular file inside the checkout")
            config = load_config(target)
            if any(not (target / path).resolve().is_relative_to(target) for path in config.paths):
                raise ConfigError("scan.paths must resolve inside the target checkout")
            folder = output / "repositories" / name
            folder.mkdir(parents=True, exist_ok=True)
            raw_output = folder / "scan.json"
            scan = Scanner(scanner_bin, config).run(target, raw_output)
            if scan.exit_code != 128 and (scan.exit_code not in (0, 1) or not scan.raw):
                raise RuntimeError("OSV-Scanner did not produce a usable report. Check the scan log.")
            findings = [finding for finding in scan.findings if not config.is_ignored(finding.all_ids)]
            (folder / "findings.csv").write_text(render_csv(findings, set(), name, "baseline"), encoding="utf-8")
            summary = render_summary(
                findings, config=config, mode="baseline", commit=result["commit"],
                baseline_count=0, ignored_count=len(scan.findings) - len(findings),
                annotations_truncated=False, no_dependency_files=scan.exit_code == 128,
            )
            files = "\n".join(f"- {json.dumps(path, ensure_ascii=False)}" for path in scan.dependency_files)
            warnings = "\n".join(f"- {warning}" for warning in scan.warnings)
            (folder / "summary.md").write_text(
                f"# Baseline scan for {name}\n\n{summary}\n\n"
                f"### Dependency files\n\n{files or 'No file list reported.'}\n\n"
                f"### Warnings\n\n{warnings or 'None.'}\n", encoding="utf-8",
            )
            status = "no dependency files" if scan.exit_code == 128 else ("findings" if findings else "scanned")
            return {**result, "status": status, "findings": len(findings), "note": "",
                    "report": (folder / "summary.md").relative_to(output).as_posix()}
    except (ConfigError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        return {**result, "status": "failed", "note": str(error)}


def write_reports(output: Path, results: list[dict], total: int, *, artifact_links: bool) -> str:
    rows = sorted(results, key=lambda result: result["repository"].casefold())
    fields = ["repository", "branch", "commit", "status", "findings", "report", "note"]
    if artifact_links:
        with (output / "results.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
    lines = [
        "# First scan", "", f"Processed **{len(rows)} of {total}** target repositories.", "",
        "| Repository | Result | Findings | Report | Note |", "| --- | --- | ---: | --- | --- |",
    ]
    for row in (rows if artifact_links else rows[:200]):
        report = row.get("report")
        link = (f"[Summary]({report})" if artifact_links else f"`{report}`") if report else "—"
        note = row["note"].replace("|", "\\|").replace("\n", " ")[:400]
        lines.append(f"| `{row['repository']}` | {row['status']} | {row['findings'] if row['findings'] is not None else '—'} | {link} | {note} |")
    if not artifact_links:
        lines.extend(["", "Download **osv-pulse-first-scan** for the complete table and individual reports."])
    report = "\n".join(lines) + "\n"
    if artifact_links:
        (output / "summary.md").write_text(report, encoding="utf-8")
    return report


def main() -> int:
    app_id = os.environ.pop("OSV_PULSE_APP_ID")
    key = os.environ.pop("OSV_PULSE_PRIVATE_KEY")
    runner = os.environ["GITHUB_REPOSITORY"]
    output = Path(os.environ["OSV_PULSE_WORKDIR"])
    output.mkdir(parents=True, exist_ok=True)
    target = os.getenv("OSV_PULSE_FIRST_SCAN_TARGET", "").strip().casefold()
    requested_id = os.getenv("OSV_PULSE_INSTALLATION_ID", "").strip()
    scanner_bin = os.getenv("OSV_SCANNER_BIN", "osv-scanner")

    def auth() -> GitHubClient:
        return GitHubClient(app_jwt(app_id, key))

    owner, repo = runner.split("/", 1)
    installation = github_request(auth(), "GET", f"/repos/{quote(owner)}/{quote(repo)}/installation")["id"]
    if requested_id and requested_id != str(installation):
        raise RuntimeError("The runner's current GitHub App installation differs from the requested installation.")
    repos = [
        repo for repo in installed_repositories(auth, installation)
        if repo["full_name"].casefold() != runner.casefold()
        and (not target or repo["full_name"].casefold() == target)
    ]
    if target and not repos:
        raise RuntimeError("The requested target is outside the App installation or is the runner itself.")
    print(f"Found {len(repos)} target repositories. Running up to {CONCURRENT_SCANS} scans at a time.", flush=True)
    results: list[dict] = []
    write_reports(output, results, len(repos), artifact_links=True)
    with ThreadPoolExecutor(max_workers=CONCURRENT_SCANS) as pool:
        tasks = [pool.submit(scan_repository, repo, auth, installation, output, scanner_bin) for repo in repos]
        for task in as_completed(tasks):
            row = task.result()
            results.append(row)
            print(f"[{len(results)}/{len(repos)}] {row['repository']}: {row['status']}", flush=True)
            if len(results) % 10 == 0 or len(results) == len(repos):
                write_reports(output, results, len(repos), artifact_links=True)
    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as handle:
            handle.write(write_reports(output, results, len(repos), artifact_links=False))
    return int(any(result["status"] == "failed" for result in results))


if __name__ == "__main__":
    raise SystemExit(main())
