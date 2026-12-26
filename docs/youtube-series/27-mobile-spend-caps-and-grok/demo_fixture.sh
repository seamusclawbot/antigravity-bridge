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
  env -i XAI_API_KEY=offline-demo PATH="$PATH" HOME="$PWD" TMPDIR="$PWD" PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="$REPO_ROOT/src" "${cli[@]}" "$@"
}

expect_refusal() {
  local result=0 message
  message="$(bridge "$@" --max-spend-usd 2.0 2>&1)" || result=$?
  printf '%s\n' "$message"
  [[ $result == 2 && $message == *"without a pricing table"* ]]
}
expect_refusal connect grok --model demo --dry-run
expect_refusal local-model run --url http://127.0.0.1:8080/v1 --model coder --context 8192 --max-output 2048
