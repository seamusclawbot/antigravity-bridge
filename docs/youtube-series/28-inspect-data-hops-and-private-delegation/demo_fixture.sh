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

bridge privacy explain --file "$REPO_ROOT/profiles/swarm-hybrid.json" --include-search
profile="$REPO_ROOT/profiles/gemini.json"
bridge privacy explain --file "$profile" --include-search
printf '%s%s%032d\n' sk - 7 > sample.diff
report="$(bridge privacy simulate --file "$profile" --input-file sample.diff --dlp redact --json)"
[[ $report != *"$(cat sample.diff)"* ]]
printf '%s\n' "$report"
result=0
bridge privacy validate --file "$profile" --require-zero-external || result=$?
[[ $result == 2 ]]
