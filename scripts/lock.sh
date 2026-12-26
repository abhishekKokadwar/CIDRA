#!/usr/bin/env bash
# Rewrite requirements.txt and requirements-dev.txt from pyproject.toml: exact versions
# and hashes, for every Python and system CIDRA supports. Needs uv. Versions already
# locked are kept; pass --upgrade to take newer ones, at least 7 days old.
set -euo pipefail
cd "$(dirname "$0")/.."
export UV_CUSTOM_COMPILE_COMMAND="bash scripts/lock.sh"
lock() { uv pip compile --quiet --universal --python-version 3.10 --generate-hashes --exclude-newer "7 days" "$@"; }
lock pyproject.toml -o requirements.txt "$@"
lock pyproject.toml --extra dev --group ci -c requirements.txt -o requirements-dev.txt "$@"
