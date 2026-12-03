"""Sign GitHub App API requests with the App private key."""

import base64
import json
import subprocess
import tempfile
import time


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def app_jwt(app_id: str, private_key: str) -> str:
    now = int(time.time())
    header = b64url(b'{"alg":"RS256","typ":"JWT"}')
    payload = b64url(json.dumps({"iat": now - 60, "exp": now + 540, "iss": app_id.strip()}).encode())
    message = f"{header}.{payload}"
    with tempfile.NamedTemporaryFile() as key:
        key.write((private_key.rstrip() + "\n").encode())
        key.flush()
        signed = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", key.name],
            input=message.encode(), capture_output=True, timeout=15,
        )
    if signed.returncode:
        raise RuntimeError("OpenSSL could not sign the GitHub App JWT. Check the App private key.")
    return f"{message}.{b64url(signed.stdout)}"
