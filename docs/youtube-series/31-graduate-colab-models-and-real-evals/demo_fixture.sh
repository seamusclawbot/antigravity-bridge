#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
TMPDIR_DEMO="$(mktemp -d)"
trap 'rm -rf "$TMPDIR_DEMO"' EXIT
cli=("$REPO_ROOT/.venv/bin/python" -m agy_bridge.cli.main)
if [[ ! -x "${cli[0]}" ]]; then
  cli=(agy-bridge)
fi
cd "$TMPDIR_DEMO"
bridge() {
  env -i PATH="$PATH" HOME="$PWD" TMPDIR="$PWD" PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="$REPO_ROOT/src" "${cli[@]}" "$@"
}

bridge graduate init-suite --out suite.jsonl
test -s suite.jsonl
bridge eval history --action show --json
