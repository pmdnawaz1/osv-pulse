#!/usr/bin/env python3
"""Open a pull request to update an existing private osv-pulse runner."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

from setup_common import ROOT, STATE_PATH, SetupError, load_state, require_tools, run

TITLE = "Update osv-pulse runner"


def git(*args: str, cwd: Path = ROOT) -> str:
    return run(
        ["git", "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential", *args],
        cwd=cwd,
    ).stdout


def copy_tracked_runner_files(destination: Path) -> None:
    paths = git(
        "ls-files", "-z", "--", "runner/.github/workflows/runner.yml",
        "runner/.github/workflows/check-release.yml", "runner/.github/workflows/first-scan.yml",
        "runner/osv_pulse", "runner/README.md",
    )
    files = [Path(name).relative_to("runner") for name in paths.split("\0") if name]
    for relative in files:
        source = ROOT / "runner" / relative
        target = destination / relative
        parents = (relative, *relative.parents)
        if any((ROOT / "runner" / path).is_symlink() for path in parents):
            raise SetupError(f"runner source uses a symbolic link: {relative}")
        if not source.is_file():
            raise SetupError(f"tracked runner file is missing: {relative}")
        if any((destination / path).is_symlink() for path in parents):
            raise SetupError(f"runner destination uses a symbolic link: {relative}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    git("add", "--", *(str(path) for path in files), cwd=destination)


def update_runner(repo: str, dry_run: bool) -> str | None:
    info = json.loads(run(["gh", "repo", "view", repo, "--json", "isPrivate,defaultBranchRef,url"]).stdout)
    base = (info.get("defaultBranchRef") or {}).get("name")
    if not info["isPrivate"] or not base:
        raise SetupError(f"{repo} must be private and have an existing default branch")
    print(f"Checking {repo} ({base})", flush=True)
    with tempfile.TemporaryDirectory(prefix="osv-pulse-runner-update-") as temporary:
        checkout = Path(temporary)
        git("clone", "--quiet", "--single-branch", "--branch", base, "--", info["url"], str(checkout))
        copy_tracked_runner_files(checkout)
        changes = git("diff", "--cached", "--stat", cwd=checkout).strip()
        if not changes:
            print("The runner already has the current files.")
            return None
        print(changes)
        if dry_run:
            print("Dry run. GitHub was not changed.")
            return None

        tree = git("write-tree", cwd=checkout).strip()
        parent = git("rev-parse", "HEAD", cwd=checkout).strip()
        branch = f"osv-pulse/update-runner-{parent[:12]}-{tree[:12]}"
        existing = run(
            ["gh", "pr", "list", "-R", repo, "--state", "open", "--head", branch, "--base", base,
             "--limit", "1", "--json", "url", "--jq", ".[0].url // empty"],
        ).stdout.strip()
        if existing:
            return existing

        ref = f"refs/heads/{branch}"
        if git("ls-remote", "--heads", "origin", ref, cwd=checkout).strip():
            git("fetch", "--quiet", "origin", ref, cwd=checkout)
            if git("rev-parse", "FETCH_HEAD^{tree}", cwd=checkout).strip() != tree:
                raise SetupError(f"{branch} already exists with different files")
        else:
            author = git("config", "user.name").strip()
            email = git("config", "user.email").strip()
            git("-c", f"user.name={author}", "-c", f"user.email={email}", "commit", "-m", TITLE, cwd=checkout)
            git("push", "origin", f"HEAD:{ref}", cwd=checkout)
        return run(
            ["gh", "pr", "create", "-R", repo, "--base", base, "--head", branch,
             "--title", TITLE, "--body", "Update the workflows, scanner files, and documentation from the osv-pulse checkout."],
        ).stdout.strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", metavar="OWNER/REPO", help="Override the runner from local bootstrap state")
    parser.add_argument("--dry-run", action="store_true", help="Show changes without pushing or opening a PR")
    args = parser.parse_args()
    require_tools(["gh", "git"])
    if args.repo:
        repo = args.repo
    elif STATE_PATH.is_file():
        state = load_state()
        repo = f"{state['owner']}/{state['runner_repo']}"
    else:
        login = run(["gh", "api", "user", "--jq", ".login"]).stdout.strip()
        repo = f"{login}/osv-pulse-runner"
    if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo):
        raise SetupError("provide the private runner as OWNER/REPO")
    url = update_runner(repo, args.dry_run)
    if url:
        print(f"Review and merge the runner update: {url}")


if __name__ == "__main__":
    try:
        main()
    except (SetupError, OSError, KeyError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
