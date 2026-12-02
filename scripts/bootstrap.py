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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_common import (  # noqa: E402
    ROOT,
    SECRET_VALUES,
    SetupError,
    WORKER_DIR,
    account_type,
    api_with_token,
    app_jwt,
    deploy_worker,
    gh_api,
    hide_secrets,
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
    print(f"\n[{number}/8] {text}", flush=True)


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


def set_runner_secrets(owner: str, repo: str, app_id: str, private_key: str) -> None:
    full = f"{owner}/{repo}"
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as handle:
        handle.write(str(app_id))
        id_path = handle.name
    with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False) as handle:
        handle.write(private_key)
        key_path = handle.name
    try:
        run(["gh", "secret", "set", "OSV_PULSE_APP_ID", "-R", full, "--body-file", id_path])
        run(["gh", "secret", "set", "OSV_PULSE_PRIVATE_KEY", "-R", full, "--body-file", key_path])
    finally:
        Path(id_path).unlink(missing_ok=True)
        Path(key_path).unlink(missing_ok=True)


def copy_runner_files(destination: Path) -> None:
    source = ROOT / "runner"
    (destination / ".github" / "workflows").mkdir(parents=True)
    shutil.copy2(source / ".github" / "workflows" / "runner.yml", destination / ".github" / "workflows")
    shutil.copytree(source / "osv_pulse", destination / "osv_pulse", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(source / "README.md", destination)


def create_runner_repo(owner: str, repo: str) -> None:
    status, info = gh_api("GET", f"/repos/{owner}/{repo}")
    if status == 0 and (not isinstance(info, dict) or info.get("private") is not True):
        raise SetupError(f"{owner}/{repo} must be private before installing the runner")
    if status != 0:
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
    return parser.parse_args()


def main() -> int:
    args = parse_args()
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
            f"register a private GitHub App named {app_name} on {app_owner}",
            f"create the private repo {owner}/{repo} and push the runner files",
            "set the Worker secrets: " + ", ".join(sorted(REQUIRED_WORKER_SECRETS)),
            "set the runner Actions secrets: OSV_PULSE_APP_ID, OSV_PULSE_PRIVATE_KEY",
            "open the App install page and verify the installation",
            "write ~/.config/osv-pulse/setup.json and run make doctor",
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

    step(2, "Register the GitHub App")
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
    print(f"  App registered: #{app_id} ({app.get('slug', '')})")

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
    print("  Worker secrets set")

    step(5, "Set the runner Actions secrets")
    set_runner_secrets(owner, repo, app_id, private_key)
    print("  Actions secrets set")

    step(6, "Install the GitHub App")
    slug = str(app.get("slug", ""))
    install_url = f"https://github.com/apps/{quote(slug)}/installations/new"
    print(f"  Open: {install_url}")
    print("  Choose the account and install it on all repositories (or include the runner repo).")
    open_browser_page(install_url)
    input("  Press Enter when the installation is finished... ")
    verify_installation(app_id, private_key, owner, repo)
    print("  Installation verified")

    step(7, "Save local setup state")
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
    print("  Saved to ~/.config/osv-pulse/setup.json (mode 0600)")

    step(8, "Run the health checks")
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
