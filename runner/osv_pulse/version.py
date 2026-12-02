"""Release version shared by the runner and Worker."""

import json
import re
from pathlib import Path

VERSION = json.loads(Path(__file__).with_name("release.json").read_text(encoding="utf-8"))["version"]


def stable_version(value: str) -> tuple[int, ...]:
    match = re.fullmatch(r"v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", value)
    if not match:
        raise ValueError(f"expected a stable major.minor.patch version, got {value!r}")
    return tuple(map(int, match.groups()))
