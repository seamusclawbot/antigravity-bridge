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

bridge compat check --no-local-probe --json
bridge cloudrun plan --project demo-project --region us-central1 --model demo-model --json
bridge a2a export --json
bridge adapter status --json
bridge attest gcp-cs --help >/dev/null
bridge attest ita --help >/dev/null
bridge ledger --window 24h --json
printf '%s\n' '{"model":{"id":"demo-model"}}' | bridge statusline --offline --show-model --json
