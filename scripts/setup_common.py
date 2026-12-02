"""Shared helpers for the bootstrap and doctor commands."""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
WORKER_DIR = ROOT / "worker"
STATE_PATH = Path.home() / ".config" / "osv-pulse" / "setup.json"

REQUIRED_APP_PERMISSIONS = {
    "contents": "write",
    "checks": "write",
    "pull_requests": "read",
    "issues": "write",
}
REQUIRED_APP_EVENTS = {"pull_request", "push"}
REQUIRED_WORKER_SECRETS = {
    "GITHUB_WEBHOOK_SECRET",
    "GITHUB_APP_ID",
    "GITHUB_PRIVATE_KEY",
    "RUNNER_OWNER",
    "RUNNER_REPO",
}
REQUIRED_RUNNER_SECRETS = {"OSV_PULSE_APP_ID", "OSV_PULSE_PRIVATE_KEY"}


class SetupError(Exception):
    pass


SECRET_VALUES: list[str] = []
VERBOSE = False
SHOW_PROGRESS = False


def hide_secrets(text: str) -> str:
    for value in SECRET_VALUES:
        if value:
            text = text.replace(value, "***")
    return text


def run(
    command: list[str],
    *,
    cwd: Path | None = None,
    input_text: str | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    label = " ".join(command[:2])
    started = time.monotonic()
    done = threading.Event()
    spinner = None
    if VERBOSE:
        print(f"  Running {label}", file=sys.stderr, flush=True)
    elif SHOW_PROGRESS and sys.stderr.isatty():
        def animate() -> None:
            while True:
                for frame in "|/-\\":
                    print(f"\r  {frame} {label}…", end="", file=sys.stderr, flush=True)
                    if done.wait(0.15):
                        return

        spinner = threading.Thread(target=animate)
        spinner.start()
    try:
        result = subprocess.run(
            command,
            cwd=str(cwd) if cwd else None,
            input=input_text,
            text=True,
            capture_output=True,
        )
    finally:
        done.set()
        if spinner:
            spinner.join()
            print("\r\033[K", end="", file=sys.stderr, flush=True)
    if VERBOSE:
        elapsed = time.monotonic() - started
        print(f"  Finished {label} (exit {result.returncode}, {elapsed:.1f}s)", file=sys.stderr, flush=True)
    if check and result.returncode != 0:
        detail = hide_secrets((result.stderr or result.stdout).strip()[-1500:])
        display = hide_secrets(" ".join(command))
        raise SetupError(f"command failed: {display}\n{detail}")
    return result


def require_tools(names: list[str]) -> None:
    missing = [name for name in names if shutil.which(name) is None]
    if missing:
        raise SetupError(f"missing tools: {', '.join(missing)}")


def gh_api(method: str, path: str, payload: dict[str, Any] | None = None) -> tuple[int, Any]:
    command = ["gh", "api", "--method", method, path]
    if payload is not None:
        command += ["--input", "-"]
    result = run(command, input_text=json.dumps(payload) if payload is not None else None, check=False)
    if result.returncode != 0:
        return result.returncode, result.stderr.strip()
    text = result.stdout.strip()
    return 0, json.loads(text) if text else None


def fetch_url(
    method: str,
    url: str,
    token: str | None = None,
    payload: dict[str, Any] | None = None,
) -> tuple[int, Any]:
    body = json.dumps(payload).encode() if payload is not None else None
    headers = {
        "accept": "application/vnd.github+json",
        "content-type": "application/json",
        "x-github-api-version": "2022-11-28",
        "user-agent": "osv-pulse-setup",
    }
    if token:
        headers["authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            text = response.read().decode()
            return response.status, json.loads(text) if text else {}
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode(errors="replace")
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        return 0, str(exc) or type(exc).__name__


def api_with_token(
    method: str,
    path: str,
    token: str | None = None,
    payload: dict[str, Any] | None = None,
) -> tuple[int, Any]:
    url = f"https://api.github.com{path}"
    status, data = fetch_url(method, url, token, payload)
    if method == "GET":
        for delay in (1, 2):
            if status not in (0, 502, 503, 504):
                break
            if VERBOSE:
                print(f"  Retrying GitHub API request in {delay}s", file=sys.stderr, flush=True)
            time.sleep(delay)
            status, data = fetch_url(method, url, token, payload)
    return status, data


def api_failure(status: int, detail: Any) -> str:
    if status == 0:
        return f"connection to GitHub failed ({hide_secrets(str(detail))}); rerun bootstrap to reuse the saved setup"
    return f"HTTP {status}"


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def app_jwt(app_id: str, private_key: str) -> str:
    now = int(time.time())
    header = b64url(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = b64url(
        json.dumps(
            {"iat": now - 60, "exp": now + 540, "iss": str(app_id).strip()},
            separators=(",", ":"),
        ).encode()
    )
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "app"
        key_path = base.with_suffix(".pem")
        input_path = base.with_suffix(".in")
        sig_path = base.with_suffix(".sig")
        key_path.write_text(private_key if private_key.endswith("\n") else private_key + "\n", encoding="utf-8")
        os.chmod(key_path, 0o600)
        input_path.write_bytes(f"{header}.{payload}".encode())
        signed = run(
            ["openssl", "dgst", "-sha256", "-sign", str(key_path), "-out", str(sig_path), str(input_path)],
            check=False,
        )
        if signed.returncode != 0:
            raise SetupError(f"could not sign the App JWT: {signed.stderr.strip()}")
        return f"{header}.{payload}.{b64url(sig_path.read_bytes())}"


def save_state(state: dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=STATE_PATH.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            json.dump(state, handle, indent=2)
            handle.write("\n")
            handle.close()
            temporary.replace(STATE_PATH)
        finally:
            temporary.unlink(missing_ok=True)


def load_state() -> dict[str, Any]:
    if not STATE_PATH.is_file():
        raise SetupError(f"no setup found at {STATE_PATH}. Run 'make bootstrap' first.")
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def account_type(owner: str) -> str:
    status, data = gh_api("GET", f"/users/{owner}")
    if status == 0 and isinstance(data, dict):
        return str(data.get("type", "User"))
    return "User"


def deploy_worker() -> str:
    result = run(["npx", "wrangler", "deploy"], cwd=WORKER_DIR)
    output = result.stdout + result.stderr
    candidates = [
        line.strip()
        for line in output.replace("\x1b", "").splitlines()
        if ".workers.dev" in line
    ]
    import re

    urls = re.findall(r"https://[\w.-]+\.workers\.dev", " ".join(candidates))
    if not urls:
        raise SetupError("wrangler did not print a workers.dev URL. Copy it from the output and pass --worker-url.")
    return urls[-1]
