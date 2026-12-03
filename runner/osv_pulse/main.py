"""Run a scan from a GitHub Actions dispatch and publish a check run.

All inputs come from environment variables so the same code can be called by the
workflow or by a local script. See runner/README.md for the full list.
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .annotations import build_annotations
from .config import ConfigError, load_config
from .github_client import GitHubClient
from .models import Finding
from .report import render_csv
from .scanner import Scanner
from .version import VERSION

COMMENT_MARKER = "<!-- osv-pulse:managed-comment -->"


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def _load_payload() -> dict[str, Any]:
    raw = _env("OSV_PULSE_PAYLOAD")
    payload_file = _env("OSV_PULSE_PAYLOAD_FILE")
    if payload_file and Path(payload_file).is_file():
        raw = Path(payload_file).read_text(encoding="utf-8")
    if not raw.strip():
        raise RuntimeError("OSV_PULSE_PAYLOAD is empty")
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise RuntimeError("OSV_PULSE_PAYLOAD must be a JSON object")
    return payload


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def render_summary(
    findings: list[Finding],
    *,
    config: Any,
    mode: str,
    commit: str,
    baseline_count: int,
    ignored_count: int,
    annotations_truncated: bool,
    no_dependency_files: bool = False,
    include_context: bool = True,
) -> str:
    noun = "vulnerability" if len(findings) == 1 else "vulnerabilities"
    label = f"new {noun}" if mode == "pr" else noun
    lines = [
        "## No dependency files scanned" if no_dependency_files else f"## osv-pulse: {len(findings)} {label} found",
        "",
    ]

    if findings:
        lines.extend(
            [
                "| Severity | Advisory | Package | Installed | Fixed in | File |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for finding in findings[:25]:
            fixed = finding.fixed_version or "no fix yet"
            lines.append(
                "| {severity} | [{id}](https://osv.dev/vulnerability/{id}) | {package}@{version} "
                "| {version} | {fixed} | `{path}` |".format(
                    severity=finding.severity.title(),
                    id=finding.canonical,
                    package=finding.package,
                    version=finding.version,
                    fixed=fixed,
                    path=finding.path,
                )
            )
        if len(findings) > 25:
            lines.extend(["", f"_...and {len(findings) - 25} more. See the CSV report for the full list._"])
    elif no_dependency_files:
        lines.append("The scanner found no dependency files in the configured paths.")
    else:
        lines.append("No vulnerabilities found in the scanned paths.")

    lines.extend(["", "### Scan details", ""])
    if include_context:
        lines.extend([f"- Commit: `{commit}`", f"- Trigger: `{mode}`"])
    lines.extend(
        [
            f"- Fail at: `{config.fail_on_severity}`"
            + (" (warnings only)" if not config.block_merge else ""),
            f"- Config: `{config.config_file or 'defaults (no .osv-pulse.yml)'}`",
            f"- Runner version: `{VERSION}`",
        ]
    )
    if mode == "pr":
        lines.append(f"- Pre-existing findings not counted: {baseline_count}")
    if ignored_count:
        lines.append(f"- Findings hidden by ignore rules: {ignored_count}")
    if annotations_truncated:
        lines.append("- Only the first 50 inline annotations are shown.")
    return "\n".join(lines)


def job_run_url() -> str:
    server = _env("GITHUB_SERVER_URL", "https://github.com")
    repository = _env("GITHUB_REPOSITORY")
    run_id = _env("GITHUB_RUN_ID")
    if repository and run_id:
        return f"{server}/{repository}/actions/runs/{run_id}"
    return ""


def pr_comment_body(summary: str, commit: str, run_url: str = "") -> str:
    body = (
        f"{COMMENT_MARKER}\n\n"
        f"{summary[:60000]}\n\n"
        f"---\n\n_Updated automatically by osv-pulse for commit `{commit}`._\n"
    )
    if run_url:
        body += (
            f"\nCSV report: [runner job artifacts]({run_url}) "
            "(requires access to the runner repository).\n"
        )
    return body


def main() -> int:
    payload = _load_payload()
    repository = payload.get("repository") or {}
    owner = str(repository.get("owner", ""))
    repo_name = str(repository.get("name", ""))
    head_sha = str(payload.get("headSha", ""))
    mode = str(payload.get("mode", ""))
    branch = str(payload.get("branch") or "")
    pr_number: int | None = None
    try:
        raw_number = (payload.get("pr") or {}).get("number")
        if raw_number is not None:
            pr_number = int(raw_number)
    except (TypeError, ValueError):
        pr_number = None

    work_dir = Path(_env("OSV_PULSE_WORKDIR", ".osv-pulse-work")).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    target = Path(_env("OSV_PULSE_TARGET_DIR", ".")).resolve()
    base_dir_raw = _env("OSV_PULSE_BASE_DIR")
    base_dir = Path(base_dir_raw).resolve() if base_dir_raw else None

    token = _env("OSV_PULSE_TOKEN")
    client = GitHubClient(token) if token else None

    def publish(conclusion: str, title: str, summary: str, annotations: list[dict[str, Any]] | None = None) -> str:
        report = (
            f"# osv-pulse scan summary\n\n"
            f"- Repository: `{owner}/{repo_name}`\n"
            f"- Commit: `{head_sha}`\n"
            f"- Trigger: `{mode}`\n"
            f"- Check result: **{conclusion}**\n\n"
            f"{summary}"
        ).rstrip()
        (work_dir / "summary.md").write_text(report + "\n", encoding="utf-8")
        body: dict[str, Any] = {
            "name": "osv-pulse",
            "head_sha": head_sha,
            "status": "completed",
            "conclusion": conclusion,
            "completed_at": _now(),
            "details_url": job_run_url() or "https://osv.dev",
            "output": {"title": title, "summary": report[:65000], "text": ""},
        }
        if annotations:
            body["output"]["annotations"] = annotations

        if client is None:
            print(f"[osv-pulse] {conclusion}: {title}\n{report}", flush=True)
        else:
            status, response = client.create_check_run(owner, repo_name, body)
            if not 200 <= status < 300:
                print(f"[osv-pulse] could not publish check: HTTP {status} {response}", flush=True)
            else:
                print(f"[osv-pulse] published check: {conclusion}", flush=True)
        return report

    def publish_pr_comment(summary: str) -> None:
        if client is None or not owner or not repo_name or pr_number is None:
            return
        body = pr_comment_body(summary, head_sha, job_run_url())
        comments = client.list_issue_comments(owner, repo_name, pr_number)
        existing = next(
            (item for item in comments if COMMENT_MARKER in str(item.get("body", ""))),
            None,
        )
        if existing:
            status, response = client.update_issue_comment(
                owner, repo_name, int(existing["id"]), body
            )
            action = "updated"
        else:
            status, response = client.create_issue_comment(owner, repo_name, pr_number, body)
            action = "created"
        if not 200 <= status < 300:
            print(
                f"[osv-pulse] could not post or update the PR comment: HTTP {status} {response}",
                flush=True,
            )
        else:
            print(f"[osv-pulse] {action} PR comment #{pr_number}", flush=True)

    try:
        config = load_config(target)
    except ConfigError as exc:
        publish("failure", "Invalid .osv-pulse.yml", f"## Invalid .osv-pulse.yml\n\nFix the config file and rerun.\n\n{exc}")
        print(f"[osv-pulse] config error: {exc}", file=sys.stderr, flush=True)
        return 1

    if not config.scan_enabled_for(mode, branch):
        publish(
            "neutral",
            "Scan skipped by configuration",
            f"## Scan skipped by configuration\n\nThe `{mode}` trigger is disabled in `{config.config_file or 'defaults'}`.",
        )
        return 0

    try:
        scanner = Scanner(_env("OSV_SCANNER_BIN", "osv-scanner"), config)
        head = scanner.run(target, work_dir / "head.json")

        # SARIF carries file and line information for inline annotations.
        sarif_path = work_dir / "head.sarif"
        try:
            scanner.run(target, sarif_path, "sarif")
        except Exception as exc:  # annotations are a nice-to-have, not a scan failure
            print(f"[osv-pulse] SARIF scan skipped: {exc}", flush=True)

        findings = list(head.findings)
        warnings = list(head.warnings)
        baseline_count = 0
        base_raw = work_dir / "base.json"
        if mode == "pr" and config.pr_diff_only and base_dir and base_dir.is_dir():
            baseline = scanner.run(base_dir, base_raw)
            warnings.extend(f"Base scan: {warning}" for warning in baseline.warnings)
            baseline_keys = {item.key for item in baseline.findings}
            before = len(findings)
            findings = [item for item in findings if item.key not in baseline_keys]
            baseline_count = before - len(findings)

        ignored_count = sum(1 for item in findings if config.is_ignored(item.all_ids))
        findings = [item for item in findings if not config.is_ignored(item.all_ids)]
        blocking = [item for item in findings if config.is_blocking(item)]

        all_ids = {value for item in findings for value in item.all_ids}
        blocking_ids = {value for item in blocking for value in item.all_ids}
        annotations, truncated = build_annotations(sarif_path, target, all_ids, blocking_ids)

        csv_path = work_dir / "findings.csv"
        csv_path.write_text(
            render_csv(
                findings,
                {item.canonical for item in blocking},
                f"{owner}/{repo_name}",
                "diff" if mode == "pr" else "full",
            ),
            encoding="utf-8",
        )

        if not blocking:
            conclusion = "success"
        elif config.block_merge:
            conclusion = "failure"
        else:
            conclusion = "neutral"

        summary = render_summary(
            findings,
            config=config,
            mode=mode,
            commit=head_sha,
            baseline_count=baseline_count,
            ignored_count=ignored_count,
            annotations_truncated=truncated,
            no_dependency_files=head.exit_code == 128,
            include_context=False,
        )
        summary += "\n\n### Dependency files\n"
        if head.dependency_files:
            count = len(head.dependency_files)
            noun = "file" if count == 1 else "files"
            summary += f"\nThe scanner reported {count} dependency {noun} on the target commit.\n\n"
            for path in head.dependency_files[:25]:
                safe_path = json.dumps(path, ensure_ascii=False)[1:-1].replace("`", "\\u0060")
                summary += f"- `{safe_path}`\n"
            if len(head.dependency_files) > 25:
                summary += f"- {len(head.dependency_files) - 25} additional files. See the scanner log.\n"
        elif head.exit_code != 128:
            summary += "\nThe scanner did not report a file list.\n"
        if warnings:
            summary += "\n### Warnings\n\n" + "\n".join(f"- {warning}" for warning in warnings)
        title = "No dependency files scanned" if head.exit_code == 128 else f"osv-pulse: {len(findings)} finding(s)"
        report = publish(conclusion, title, summary, annotations)
        if client:
            print(report, flush=True)
        if mode == "pr" and config.pr_comment_enabled:
            try:
                publish_pr_comment(report)
            except Exception as exc:
                print(f"[osv-pulse] PR comment skipped: {exc}", flush=True)
        return 0
    except Exception as exc:
        traceback.print_exc()
        # Infrastructure problems should not block a pull request.
        publish("neutral", "osv-pulse could not finish", f"## Scan could not finish\n\n{exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
