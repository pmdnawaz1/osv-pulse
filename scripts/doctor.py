#!/usr/bin/env python3
"""Check every part of an osv-pulse setup and explain how to fix failures."""

from __future__ import annotations

import hashlib
import hmac
import json
import sys
from urllib.error import HTTPError, URLError
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_common import (  # noqa: E402
    REQUIRED_APP_EVENTS,
    REQUIRED_APP_PERMISSIONS,
    REQUIRED_RUNNER_SECRETS,
    REQUIRED_WORKER_SECRETS,
    SetupError,
    WORKER_DIR,
    api_with_token,
    app_jwt,
    fetch_url,
    gh_api,
    hide_secrets,
    load_state,
    run,
)

RANK = {"read": 1, "write": 2, "admin": 3}


def missing_app_permissions(permissions: dict) -> dict:
    return {
        name: (permissions.get(name), required)
        for name, required in REQUIRED_APP_PERMISSIONS.items()
        if RANK.get(str(permissions.get(name, "")).lower(), 0) < RANK[required]
    }


def result(name: str, status: str, detail: str) -> dict[str, str]:
    return {"name": name, "status": status, "detail": detail}


def check_all() -> list[dict[str, str]]:
    state = load_state()
    owner = str(state["owner"])
    repo = str(state["runner_repo"])
    worker_url = str(state["worker_url"]).rstrip("/")
    app_id = str(state["app_id"])
    private_key = str(state["private_key"])
    webhook_secret = str(state["webhook_secret"])
    install_url = f"https://github.com/apps/{quote(str(state.get('app_slug', '')))}/installations/new"
    results: list[dict[str, str]] = []

    missing_tools = [
        name for name in ("gh", "npx", "git", "openssl") if __import__("shutil").which(name) is None
    ]
    results.append(
        result(
            "Local tools",
            "FAIL" if missing_tools else "PASS",
            f"missing: {', '.join(missing_tools)}" if missing_tools else "gh, npx, git and openssl found",
        )
    )

    checked = run(["gh", "auth", "status"], check=False)
    results.append(
        result(
            "GitHub login",
            "PASS" if checked.returncode == 0 else "FAIL",
            "gh is authenticated" if checked.returncode == 0 else "run 'gh auth login'",
        )
    )

    status, data = fetch_url("GET", f"{worker_url}/health")
    results.append(
        result(
            "Worker health",
            "PASS" if status == 200 and isinstance(data, dict) and data.get("ok") else "FAIL",
            f"HTTP {status} at {worker_url}" if status != 200 else "endpoint responds",
        )
    )

    body = json.dumps({"zen": "keep it logically awesome"}).encode()
    signature = "sha256=" + hmac.new(webhook_secret.encode(), body, hashlib.sha256).hexdigest()
    try:
        import urllib.request

        request = urllib.request.Request(
            worker_url,
            data=body,
            method="POST",
            headers={
                "content-type": "application/json",
                "user-agent": "osv-pulse-doctor/1.0",
                "x-github-event": "ping",
                "x-hub-signature-256": signature,
            },
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            signed_status = response.status
            signed_body = json.loads(response.read().decode())
    except HTTPError as exc:
        with exc:
            signed_status = exc.code
            signed_body = None
    except (URLError, TimeoutError, ValueError):
        signed_status = None
        signed_body = None
    signed_ok = signed_status == 200 and isinstance(signed_body, dict) and signed_body.get("ok") is True
    signed_error = {
        401: "HTTP 401. The Worker rejected the signature. Check the saved webhook secret.",
        403: "HTTP 403. Check Cloudflare access rules for the webhook.",
        None: "Could not read the signed ping response. Check Worker reachability.",
    }.get(signed_status, f"Worker returned HTTP {signed_status} with an unexpected ping response.")
    results.append(
        result(
            "Webhook signature",
            "PASS" if signed_ok else "FAIL",
            "the Worker accepts a correctly signed payload"
            if signed_ok
            else signed_error,
        )
    )

    jwt = app_jwt(app_id, private_key)
    status, app = api_with_token("GET", "/app", jwt)
    permissions = app.get("permissions", {}) if isinstance(app, dict) else {}
    events = set(app.get("events", [])) if isinstance(app, dict) else set()
    bad_permissions = missing_app_permissions(permissions)
    bad_events = REQUIRED_APP_EVENTS - events
    app_ok = status == 200 and not bad_permissions and not bad_events
    app_detail = (
        "permissions and events are correct"
        if app_ok
        else f"HTTP {status}; permissions {bad_permissions or 'ok'}; missing events {sorted(bad_events) or 'none'}. Recreate the App from the manifest or fix its settings."
    )
    results.append(result("App permissions", "PASS" if app_ok else "FAIL", app_detail))

    status, installations = api_with_token("GET", "/app/installations", jwt)
    installation = None
    if isinstance(installations, list):
        installation = next(
            (
                item
                for item in installations
                if str((item.get("account") or {}).get("login", "")).lower() == owner.lower()
            ),
            None,
        )
    results.append(
        result(
            "App installation",
            "PASS" if installation else "FAIL",
            f"installed on {owner}" if installation else f"not installed on {owner}. Open {install_url}",
        )
    )
    if installation:
        missing = missing_app_permissions(installation.get("permissions") or {})
        required = ", ".join(f"{name} ({level})" for name, (_, level) in sorted(missing.items()))
        results.append(
            result(
                "Installed App permissions",
                "FAIL" if missing else "PASS",
                f"Missing {required}. Review the App settings and approve the permissions on its installation."
                if missing
                else "the installation grants the required repository permissions",
            )
        )

    status, _ = api_with_token("GET", f"/repos/{quote(owner)}/{quote(repo)}/installation", jwt)
    included = status == 200
    results.append(
        result(
            "Runner repo access",
            "PASS" if included else "FAIL",
            "the App can reach the runner repo"
            if included
            else f"the App cannot reach {repo}; include it in the installation",
        )
    )

    status, repo_info = gh_api("GET", f"/repos/{owner}/{repo}")
    repo_ok = status == 0 and isinstance(repo_info, dict)
    private_ok = repo_ok and repo_info.get("private") is True
    results.append(
        result(
            "Runner repository",
            "PASS" if private_ok else "FAIL",
            f"{owner}/{repo} exists and is private"
            if private_ok
            else f"Confirm {owner}/{repo} exists, is private, and is accessible to gh.",
        )
    )

    files_ok = True
    missing_files: list[str] = []
    for path in (".github/workflows/runner.yml", "osv_pulse/main.py", "osv_pulse/requirements.txt"):
        status, _ = gh_api("GET", f"/repos/{owner}/{repo}/contents/{quote(path)}")
        if status != 0:
            files_ok = False
            missing_files.append(path)
    results.append(
        result(
            "Runner files",
            "PASS" if files_ok else "FAIL",
            "workflow and scanner code are present"
            if files_ok
            else f"missing or unreadable: {', '.join(missing_files)}. Check the runner's default branch.",
        )
    )

    listed = run(["gh", "secret", "list", "-R", f"{owner}/{repo}", "--json", "name", "--jq", ".[].name"], check=False)
    names_found = set(listed.stdout.split()) if listed.returncode == 0 else set()
    missing_secrets = REQUIRED_RUNNER_SECRETS - names_found
    results.append(
        result(
            "Runner secrets",
            "PASS" if not missing_secrets else "FAIL",
            "both Actions secrets are set"
            if not missing_secrets
            else f"missing or unreadable: {', '.join(sorted(missing_secrets))}. Check the runner's Actions secrets.",
        )
    )

    listed = run(["npx", "wrangler", "secret", "list"], cwd=WORKER_DIR, check=False)
    worker_output = hide_secrets(listed.stdout + listed.stderr)
    missing_worker = {
        name for name in REQUIRED_WORKER_SECRETS if name not in worker_output
    }
    results.append(
        result(
            "Worker secrets",
            "PASS" if not missing_worker else "FAIL",
            "all five Worker secrets are set"
            if not missing_worker
            else f"missing or unreadable: {', '.join(sorted(missing_worker))}. Check the configured Worker's secrets.",
        )
    )

    return results


def main() -> int:
    try:
        results = check_all()
    except SetupError as exc:
        print(f"error: {hide_secrets(str(exc))}", file=sys.stderr)
        return 1
    for item in results:
        print(f"{item['status']:4}  {item['name']}: {item['detail']}")
    failed = [item for item in results if item["status"] == "FAIL"]
    if failed:
        print(f"\n{len(failed)} check(s) failed.")
        return 1
    print("\nEverything checks out.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
