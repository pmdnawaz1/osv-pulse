#!/usr/bin/env python3
"""Set up osv-pulse end to end: Worker, GitHub App, runner repo, secrets."""

from __future__ import annotations

import argparse
import html
import json
import os
import secrets
import shutil
import sys
import tempfile
import threading
import time
import webbrowser
from getpass import getpass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

import setup_common  # noqa: E402
from setup_common import (  # noqa: E402
    ROOT,
    STATE_PATH,
    SECRET_VALUES,
    SetupError,
    WORKER_DIR,
    account_type,
    api_with_token,
    app_jwt,
    deploy_worker,
    gh_api,
    hide_secrets,
    load_state,
    run,
    save_state,
)


class CallbackHandler(BaseHTTPRequestHandler):
    code: str | None = None
    state: str | None = None

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if parsed.path == "/callback" and "code" in query:
            CallbackHandler.state = query.get("state", [None])[0]
            CallbackHandler.code = query["code"][0]
            self.send_response(200)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                b"<h1>Done</h1><p>You can close this tab and return to the terminal.</p>"
            )
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args: object) -> None:
        pass


def step(number: int, text: str) -> None:
    print(f"\n[{number}/7] {text}", flush=True)


def open_browser_page(url: str) -> None:
    try:
        opened = webbrowser.open(url)
    except Exception:
        opened = False
    if not opened:
        print(f"Open this page manually:\n  {url}", flush=True)


def wait_for_code(expected_state: str, timeout: int = 300) -> str:
    deadline = time.time() + timeout
    while not CallbackHandler.code and time.time() < deadline:
        time.sleep(0.25)
    if not CallbackHandler.code:
        print("\nThe browser callback did not arrive within five minutes.")
        redirect = input("Paste the full redirect URL: ").strip()
        query = parse_qs(urlparse(redirect).query)
        code = query.get("code", [""])[0]
        state = query.get("state", [None])[0]
    else:
        code = CallbackHandler.code
        state = CallbackHandler.state
    if not code or state != expected_state:
        raise SetupError("the redirect must contain a code and the matching state; run bootstrap again")
    return code


def build_manifest(app_name: str, worker_url: str, project_url: str, redirect_url: str) -> dict:
    return {
        "name": app_name,
        "url": project_url,
        "description": "Dependency vulnerability checks on pull requests, powered by OSV-Scanner.",
        "hook_attributes": {"url": worker_url, "active": True},
        "redirect_url": redirect_url,
        "public": False,
        "default_permissions": {
            "contents": "write",
            "checks": "write",
            "pull_requests": "read",
            "issues": "write",
        },
        "default_events": ["pull_request", "push"],
    }


def register_app(manifest: dict, app_owner: str, state: str) -> dict:
    action = (
        f"https://github.com/organizations/{quote(app_owner)}/settings/apps/new"
        if account_type(app_owner) == "Organization"
        else "https://github.com/settings/apps/new"
    )
    form = f"""<!doctype html><html><body>
<form id="f" action="{html.escape(action)}?state={html.escape(state)}" method="post">
<input type="hidden" name="manifest" value="{html.escape(json.dumps(manifest))}">
</form><script>document.getElementById('f').submit()</script>
<p>Opening GitHub…</p></body></html>"""
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as handle:
        handle.write(form)
        page = handle.name
    print("A browser tab will open. Review the app and click Create GitHub App.", flush=True)
    open_browser_page(Path(page).as_uri())
    print(f"If it did not open: {Path(page).as_uri()}", flush=True)

    code = wait_for_code(state)
    status, app = api_with_token("POST", f"/app-manifests/{quote(code)}/conversions")
    if status != 201 or not isinstance(app, dict) or not app.get("pem"):
        raise SetupError(f"app conversion failed: HTTP {status} {hide_secrets(str(app))[:500]}")
    return app


def set_worker_secrets(values: dict[str, str]) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
        json.dump(values, handle)
        path = handle.name
    os.chmod(path, 0o600)
    try:
        run(["npx", "wrangler", "secret", "bulk", path], cwd=WORKER_DIR)
    finally:
        Path(path).unlink(missing_ok=True)


def use_existing_app(app_owner: str, worker_url: str, saved: dict | None) -> dict:
    if saved:
        app_id = saved["app_id"]
        private_key = saved["private_key"]
        webhook_secret = saved["webhook_secret"]
    else:
        print(f"In GitHub App settings, set the Webhook URL to {worker_url}.")
        print("Generate and download an additional private key for the existing App.")
        print("If you lost the webhook secret, generate a new one with openssl rand -hex 32 and save it in the App.")
        app_id = input("Existing GitHub App ID: ").strip()
        key_path = Path(input("Path to the downloaded App private key (e.g. ~/Downloads/osv-pulse.private-key.pem): ").strip()).expanduser()
        try:
            private_key = key_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise SetupError(f"could not read the private key: {exc}") from exc
        webhook_secret = getpass("GitHub App webhook secret: ").strip()
    if not app_id.isascii() or not app_id.isdigit() or not webhook_secret:
        raise SetupError("provide the numeric App ID and a webhook secret")
    SECRET_VALUES.extend((private_key, webhook_secret))
    status, app = api_with_token("GET", "/app", app_jwt(app_id, private_key))
    if status != 200 or not isinstance(app, dict):
        raise SetupError(f"could not authenticate the existing App: HTTP {status}")
    if str(app.get("id")) != app_id or (app.get("owner") or {}).get("login", "").lower() != app_owner.lower():
        raise SetupError(f"the credentials must belong to App {app_id} owned by {app_owner}")
    return {**app, "pem": private_key, "webhook_secret": webhook_secret}


def set_runner_secrets(owner: str, repo: str, app_id: str, private_key: str) -> None:
    full = f"{owner}/{repo}"
    run(["gh", "secret", "set", "OSV_PULSE_APP_ID", "-R", full], input_text=app_id)
    run(["gh", "secret", "set", "OSV_PULSE_PRIVATE_KEY", "-R", full], input_text=private_key)


def copy_runner_files(destination: Path) -> None:
    source = ROOT / "runner"
    (destination / ".github" / "workflows").mkdir(parents=True)
    shutil.copy2(source / ".github" / "workflows" / "runner.yml", destination / ".github" / "workflows")
    shutil.copytree(source / "osv_pulse", destination / "osv_pulse", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(source / "README.md", destination)


def create_runner_repo(owner: str, repo: str) -> None:
    status, info = gh_api("GET", f"/repos/{owner}/{repo}")
    if status == 0:
        if not isinstance(info, dict) or info.get("private") is not True:
            raise SetupError(f"{owner}/{repo} must be private before installing the runner")
        status, branches = gh_api("GET", f"/repos/{owner}/{repo}/branches?per_page=1")
        if status != 0 or not isinstance(branches, list):
            raise SetupError(f"could not check existing branches in {owner}/{repo}")
        if branches:
            for file in (".github/workflows/runner.yml", "osv_pulse/main.py", "osv_pulse/requirements.txt"):
                status, data = gh_api("GET", f"/repos/{owner}/{repo}/contents/{quote(file)}")
                if status != 0 or not isinstance(data, dict) or data.get("type") != "file":
                    raise SetupError(f"{owner}/{repo} already has history but its default branch lacks a readable {file}")
            print(f"  Reusing existing runner: {owner}/{repo}")
            return
    else:
        path = f"/orgs/{owner}/repos" if account_type(owner) == "Organization" else "/user/repos"
        status, data = gh_api(
            "POST",
            path,
            {"name": repo, "private": True, "description": "Private osv-pulse scan runner"},
        )
        if status != 0:
            raise SetupError(f"could not create {owner}/{repo}: {hide_secrets(str(data))[:500]}")

    token = run(["gh", "auth", "token"]).stdout.strip()
    SECRET_VALUES.append(token)
    with tempfile.TemporaryDirectory() as tmp:
        destination = Path(tmp)
        copy_runner_files(destination)
        run(["git", "init", "-b", "main"], cwd=destination)
        run(["git", "add", "-A"], cwd=destination)
        run(
            [
                "git",
                "-c",
                "user.name=osv-pulse",
                "-c",
                "user.email=osv-pulse@users.noreply.github.com",
                "commit",
                "-m",
                "Set up osv-pulse runner",
            ],
            cwd=destination,
        )
        remote = f"https://x-access-token:{token}@github.com/{owner}/{repo}.git"
        run(["git", "remote", "add", "origin", remote], cwd=destination)
        run(["git", "push", "-u", "origin", "main"], cwd=destination)


def verify_installation(app_id: str, private_key: str, owner: str, repo: str) -> None:
    jwt = app_jwt(app_id, private_key)
    status, installations = api_with_token("GET", "/app/installations", jwt)
    if status != 200 or not isinstance(installations, list):
        raise SetupError(f"could not list App installations: HTTP {status}")
    match = next(
        (
            item
            for item in installations
            if str((item.get("account") or {}).get("login", "")).lower() == owner.lower()
        ),
        None,
    )
    if not match:
        raise SetupError(f"the App is not installed on {owner}. Install it from the page that was opened.")
    status, _ = api_with_token("GET", f"/repos/{quote(owner)}/{quote(repo)}/installation", jwt)
    if status != 200:
        raise SetupError(f"could not verify App access to {owner}/{repo}: HTTP {status}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", help="Org or user that owns the runner repo")
    parser.add_argument("--app-owner", help="Account that owns the App registration")
    parser.add_argument("--app-name", default="osv-pulse", help="Name for the GitHub App")
    parser.add_argument("--runner-repo", default="osv-pulse-runner")
    parser.add_argument("--worker-url", help="Skip deployment and use this Worker URL")
    parser.add_argument("--yes", action="store_true", help="Do not ask before making changes")
    parser.add_argument("--dry-run", action="store_true", help="Print the plan and exit")
    parser.add_argument("--verbose", action="store_true", help="Show subprocess progress, exit codes, and timings")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    setup_common.VERBOSE = args.verbose
    setup_common.SHOW_PROGRESS = not args.dry_run
    from setup_common import REQUIRED_WORKER_SECRETS, require_tools

    require_tools(["gh", "npx", "git", "openssl"])
    status, user = gh_api("GET", "/user")
    if status != 0:
        raise SetupError("GitHub CLI is not authenticated. Run 'gh auth login' first.")
    owner = args.owner or str(user.get("login", ""))
    app_owner = args.app_owner or owner
    repo = args.runner_repo
    project_url = f"https://github.com/{owner}/{repo}"
    app_name = args.app_name

    print("osv-pulse bootstrap")
    print(f"  Runner repo:     {owner}/{repo}")
    print(f"  App owner:       {app_owner}")
    print(f"  App name:        {app_name}")
    print(f"  Worker URL:      {args.worker_url or 'deployed by this script'}")

    if args.dry_run:
        print("\nDry run — no changes made. Planned steps:")
        for line in [
            f"deploy the Worker in {WORKER_DIR}",
            f"reuse an existing GitHub App or register {app_name} on {app_owner}",
            "save App credentials in ~/.config/osv-pulse/setup.json for retries",
            f"initialize or reuse the private runner repository {owner}/{repo}",
            "set the Worker secrets: " + ", ".join(sorted(REQUIRED_WORKER_SECRETS)),
            "set the runner Actions secrets: OSV_PULSE_APP_ID, OSV_PULSE_PRIVATE_KEY",
            "open the App install page and verify the installation",
            "run make doctor",
        ]:
            print(f"  - {line}")
        return 0

    if not args.yes:
        answer = input("\nProceed? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("Cancelled.")
            return 1

    step(1, "Deploy the Worker")
    worker_url = args.worker_url or deploy_worker()
    print(f"  Worker: {worker_url}")

    step(2, "Configure the GitHub App")
    saved = load_state() if STATE_PATH.is_file() else None
    if saved and (saved["owner"], saved["runner_repo"], saved["app_owner"], saved["worker_url"]) != (
        owner, repo, app_owner, worker_url
    ):
        saved = None
    if saved or input("Use an existing GitHub App? [y/N] ").strip().lower() in ("y", "yes"):
        app = use_existing_app(app_owner, worker_url, saved)
    else:
        server = ThreadingHTTPServer(("127.0.0.1", 0), CallbackHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        state = secrets.token_hex(16)
        redirect_url = f"http://127.0.0.1:{server.server_address[1]}/callback"
        manifest = build_manifest(app_name, worker_url, project_url, redirect_url)
        try:
            app = register_app(manifest, app_owner, state)
        finally:
            server.shutdown()
            server.server_close()

    app_id = str(app["id"])
    private_key = str(app["pem"])
    webhook_secret = app.get("webhook_secret") or ""
    if not webhook_secret:
        raise SetupError("GitHub did not return a webhook secret")
    for value in (private_key, webhook_secret):
        SECRET_VALUES.append(value)
    slug = str(app["slug"])
    save_state(
        {
            "worker_url": worker_url,
            "app_id": app_id,
            "app_slug": slug,
            "app_owner": app_owner,
            "owner": owner,
            "runner_repo": repo,
            "webhook_secret": webhook_secret,
            "private_key": private_key,
            "project_url": project_url,
        }
    )
    print(f"  App ready: #{app_id} ({slug}). Credentials saved for retries.")

    step(3, "Create the private runner repository")
    create_runner_repo(owner, repo)
    print(f"  Repository ready: {owner}/{repo}")

    step(4, "Set the Worker secrets")
    set_worker_secrets(
        {
            "GITHUB_WEBHOOK_SECRET": webhook_secret,
            "GITHUB_APP_ID": app_id,
            "GITHUB_PRIVATE_KEY": run(
                ["openssl", "pkcs8", "-topk8", "-nocrypt"], input_text=private_key
            ).stdout,
            "RUNNER_OWNER": owner,
            "RUNNER_REPO": repo,
        }
    )
    print("  Deployed Worker secrets set in Cloudflare.")
    print("  For local Worker development, configure worker/.dev.vars from worker/.dev.vars.example.")

    step(5, "Set the runner Actions secrets")
    set_runner_secrets(owner, repo, app_id, private_key)
    print("  Actions secrets set")

    step(6, "Install the GitHub App")
    install_url = f"https://github.com/apps/{quote(slug)}/installations/new"
    print(f"  Open: {install_url}")
    print("  Choose the account and install it on all repositories (or include the runner repo).")
    open_browser_page(install_url)
    input("  Press Enter when the installation is finished... ")
    verify_installation(app_id, private_key, owner, repo)
    print("  Installation verified")

    step(7, "Run the health checks")
    from doctor import check_all

    results = check_all()
    for result in results:
        print(f"  {result['status']:4} {result['name']}: {result['detail']}")
    failed = [item for item in results if item["status"] == "FAIL"]
    if failed:
        print(f"\n{failed[0]['detail']}")
        return 1
    print("\nSetup complete. Open a pull request in any installed repository to see the check.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SetupError as exc:
        print(f"error: {hide_secrets(str(exc))}", file=sys.stderr)
        raise SystemExit(1)
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        raise SystemExit(130)
