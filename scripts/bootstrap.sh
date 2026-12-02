#!/usr/bin/env bash
# Wrapper for make bootstrap.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec python3 "$ROOT/scripts/bootstrap.py" "$@"
