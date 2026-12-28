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

bridge --version
bridge list-profiles
bridge local-model silicon --json
bridge ledger --window 7d --json
bridge eval qualify --offline --json
bridge eval qualify --candidates nearai:deepseek-ai/DeepSeek-V4.1-Flash-1017,nim:nvidia/nemotron-3.5-super-vl-120b-a12b --task-class agentic --json
