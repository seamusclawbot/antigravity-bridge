#!/usr/bin/env bash
# Resumable overnight Remotion batch renderer for the 34-episode YouTube series.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERIES_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
STUDIO_DIR="$SERIES_DIR/studio"
RENDERS_DIR="$SERIES_DIR/renders"

CONCURRENCY=2
TIMEOUT_MS=60000
ONLY_LIST=""
FORCE=0
STOP_ON_ERROR=0
NO_CAFFEINATE=0
DRY_RUN=0

EPISODES=(
  "Episode00:ep00-what-is-antigravity-bridge.mp4"
  "Episode01:ep01-first-setup.mp4"
  "Episode02:ep02-discover-nearai-models.mp4"
  "Episode03:ep03-run-models-cli-ide-app.mp4"
  "Episode04:ep04-delegate-to-specialists.mp4"
  "Episode05:ep05-recommend-and-benchmark.mp4"
  "Episode06:ep06-multi-model-code-review.mp4"
  "Episode07:ep07-break-debugging-loops.mp4"
  "Episode08:ep08-quotas-and-outages.mp4"
  "Episode09:ep09-local-and-lan-servers.mp4"
  "Episode10:ep10-reuse-paid-subscriptions.mp4"
  "Episode11:ep11-two-layer-dlp.mp4"
  "Episode12:ep12-private-routing-and-abliterated.mp4"
  "Episode13:ep13-attestation-and-e2ee.mp4"
  "Episode14:ep14-vision-search-transcribe.mp4"
  "Episode15:ep15-budget-and-usage-ledger.mp4"
  "Episode16:ep16-colab-direct-hf-serving.mp4"
  "Episode17:ep17-colab-hf-fit-and-mode-a.mp4"
  "Episode18:ep18-colab-shrink-for-edge.mp4"
  "Episode19:ep19-colab-lora-finetune.mp4"
  "Episode20:ep20-colab-gpu-and-scientific-compute.mp4"
  "Episode21:ep21-outbound-mcp-server.mp4"
  "Episode22:ep22-probes-and-systems-tests.mp4"
  "Episode23:ep23-quotas-and-hard-spend-limits.mp4"
  "Episode24:ep24-clean-swarm-collaboration.mp4"
  "Episode25:ep25-custom-multi-provider-team.mp4"
  "Episode26:ep26-lightweight-side-pane-ui.mp4"
  "Episode27:ep27-mobile-spend-caps-and-grok.mp4"
  "Episode28:ep28-inspect-data-hops-and-private-delegation.mp4"
  "Episode29:ep29-validated-teams-and-automated-watchdogs.mp4"
  "Episode30:ep30-offline-gemma4-litert-and-local-search.mp4"
  "Episode31:ep31-graduate-colab-models-and-real-evals.mp4"
  "Episode32:ep32-compat-cloudrun-attest-and-v28.mp4"
  "Episode33:ep33-pypi-supply-chain-and-nim-v28.mp4"
)

usage() {
  cat <<'EOF'
Usage: render_pending.sh [options]

Sequentially renders any missing (non-empty) episode MP4s in docs/youtube-series/renders/
using nice -n 19 and atomic temp files so interrupted runs can safely resume.

Options:
  --concurrency N    Remotion Chrome concurrency (default: 2)
  --timeout MS       Remotion per-frame timeout in ms (default: 60000)
  --only LIST        Comma-separated episodes (e.g. Episode01,Episode02 or 01,02)
  --force            Re-render even if the target MP4 already exists
  --stop-on-error    Abort immediately on the first failed episode (default: continue)
  --no-caffeinate    Do not wrap the run in macOS caffeinate -i
  --dry-run          Print SKIP / RENDER plan without invoking Remotion
  -h, --help         Show this help message
EOF
}

ORIG_ARGS=("$@")
while [[ $# -gt 0 ]]; do
  case "$1" in
    --concurrency)
      CONCURRENCY="${2:?Missing value for --concurrency}"
      shift 2
      ;;
    --timeout)
      TIMEOUT_MS="${2:?Missing value for --timeout}"
      shift 2
      ;;
    --only)
      ONLY_LIST="${2:?Missing value for --only}"
      shift 2
      ;;
    --force)
      FORCE=1
      shift
      ;;
    --stop-on-error)
      STOP_ON_ERROR=1
      shift
      ;;
    --no-caffeinate)
      NO_CAFFEINATE=1
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if ! [[ "$CONCURRENCY" =~ ^[1-9][0-9]*$ ]]; then
  echo "Invalid --concurrency: $CONCURRENCY" >&2
  exit 2
fi
if ! [[ "$TIMEOUT_MS" =~ ^[1-9][0-9]*$ ]]; then
  echo "Invalid --timeout: $TIMEOUT_MS" >&2
  exit 2
fi

if [[ "$DRY_RUN" -eq 0 && "$NO_CAFFEINATE" -eq 0 && "${AGY_UNDER_CAFFEINATE:-0}" != "1" ]]; then
  if command -v caffeinate >/dev/null 2>&1; then
    if [[ ${#ORIG_ARGS[@]} -gt 0 ]]; then
      exec env AGY_UNDER_CAFFEINATE=1 caffeinate -i "$0" "${ORIG_ARGS[@]}"
    else
      exec env AGY_UNDER_CAFFEINATE=1 caffeinate -i "$0"
    fi
  fi
fi

mkdir -p "$RENDERS_DIR"

CURRENT_TMP=""
cleanup() {
  if [[ -n "$CURRENT_TMP" && -e "$CURRENT_TMP" ]]; then
    rm -f "$CURRENT_TMP"
  fi
}
on_signal() {
  echo ""
  echo "[ABORT] Signal received — cleaning up partial temp file..."
  cleanup
  exit 130
}
trap cleanup EXIT
trap on_signal INT TERM

matches_only() {
  local comp="$1"
  local num="${comp#Episode}"
  if [[ -z "$ONLY_LIST" ]]; then
    return 0
  fi
  local IFS=','
  local token norm
  for token in $ONLY_LIST; do
    token="${token#"${token%%[![:space:]]*}"}"
    token="${token%"${token##*[![:space:]]}"}"
    [[ -z "$token" ]] && continue
    if [[ "$token" == "$comp" ]]; then
      return 0
    fi
    if [[ "$token" =~ ^[0-9]+$ ]]; then
      printf -v norm "%02d" "$((10#$token))"
      if [[ "$norm" == "$num" ]]; then
        return 0
      fi
    fi
  done
  return 1
}

if [[ "$DRY_RUN" -eq 0 ]]; then
  LOG_FILE="$RENDERS_DIR/render_pending.log"
  exec > >(tee -a "$LOG_FILE") 2>&1
  echo "============================================================"
  echo "Remotion batch render started: $(date '+%Y-%m-%d %H:%M:%S %Z')"
  echo "Concurrency: $CONCURRENCY | Timeout: ${TIMEOUT_MS}ms | Force: $FORCE"
  echo "Log file: $LOG_FILE"
  echo "============================================================"
fi

START_EPOCH="$(date +%s)"
RENDERED=0
SKIPPED=0
FAILED=0
FAILED_COMPS=()

cd "$STUDIO_DIR"

for pair in "${EPISODES[@]}"; do
  comp="${pair%%:*}"
  out="${pair#*:}"
  out_path="$RENDERS_DIR/$out"
  tmp_name="${out%.mp4}.tmp.mp4"
  tmp_path="$RENDERS_DIR/$tmp_name"

  if ! matches_only "$comp"; then
    continue
  fi

  if [[ -s "$out_path" && "$FORCE" -eq 0 ]]; then
    size="$(du -h "$out_path" | awk '{print $1}')"
    echo "[SKIP] $comp ($out already exists, $size)"
    SKIPPED=$((SKIPPED + 1))
    continue
  fi

  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[DRY-RUN] Would render $comp -> $out (concurrency=$CONCURRENCY, timeout=${TIMEOUT_MS}ms)"
    RENDERED=$((RENDERED + 1))
    continue
  fi

  echo ""
  echo "=== [RENDER] $comp -> $out ($(date '+%H:%M:%S')) ==="
  rm -f "$tmp_path"
  CURRENT_TMP="$tmp_path"

  if nice -n 19 npx remotion render "$comp" "../renders/$tmp_name" \
      --codec=h264 --concurrency="$CONCURRENCY" --timeout="$TIMEOUT_MS"; then
    if [[ -s "$tmp_path" ]]; then
      mv -f "$tmp_path" "$out_path"
      CURRENT_TMP=""
      size="$(du -h "$out_path" | awk '{print $1}')"
      echo "[OK] $comp -> $out ($size)"
      RENDERED=$((RENDERED + 1))
    else
      echo "[FAIL] $comp produced empty output"
      rm -f "$tmp_path"
      CURRENT_TMP=""
      FAILED=$((FAILED + 1))
      FAILED_COMPS+=("$comp")
      [[ "$STOP_ON_ERROR" -eq 1 ]] && break
    fi
  else
    rc=$?
    echo "[FAIL] $comp exited with status $rc"
    rm -f "$tmp_path"
    CURRENT_TMP=""
    FAILED=$((FAILED + 1))
    FAILED_COMPS+=("$comp")
    [[ "$STOP_ON_ERROR" -eq 1 ]] && break
  fi
done

ELAPSED=$(( $(date +%s) - START_EPOCH ))
echo ""
echo "============================================================"
if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "Dry-run summary: Would render=$RENDERED | Skipped=$SKIPPED"
else
  echo "Batch summary (${ELAPSED}s): Rendered=$RENDERED | Skipped=$SKIPPED | Failed=$FAILED"
fi
if [[ "$FAILED" -gt 0 ]]; then
  echo "Failed compositions: ${FAILED_COMPS[*]}"
  echo "============================================================"
  exit 1
fi
echo "============================================================"
