#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
SUITE="starter"
DATA_ROOT=""
CONFIG="$REPO_ROOT/nanobot_probe/configs/volcengine_no_thinking_100k.json"
OUTPUT_ROOT=""
PYTHON="${PYTHON:-python3}"
WORKERS=5
TIMEOUT=600
RESUME=0
VERIFY_ONLY=0

usage() {
  sed -n '1,120p' "$SCRIPT_DIR/RUNTIME.md"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --suite) SUITE="$2"; shift 2 ;;
    --data-root) DATA_ROOT="$2"; shift 2 ;;
    --config) CONFIG="$2"; shift 2 ;;
    --output-root) OUTPUT_ROOT="$2"; shift 2 ;;
    --python) PYTHON="$2"; shift 2 ;;
    --workers) WORKERS="$2"; shift 2 ;;
    --timeout) TIMEOUT="$2"; shift 2 ;;
    --resume) RESUME=1; shift ;;
    --verify-only) VERIFY_ONLY=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ "$SUITE" != "starter" && "$SUITE" != "full" ]]; then
  echo "--suite must be starter or full" >&2
  exit 2
fi
if [[ -z "$OUTPUT_ROOT" ]]; then
  OUTPUT_ROOT="$REPO_ROOT/outputs/public_mtts_v21_collaborator/$SUITE"
fi
if [[ -z "$DATA_ROOT" ]]; then
  echo "--data-root is required" >&2
  exit 2
fi
if [[ ! -d "$DATA_ROOT" ]]; then
  echo "runtime data root not found: $DATA_ROOT" >&2
  exit 2
fi
DATA_ROOT="$(cd "$DATA_ROOT" && pwd)"
if [[ ! -f "$DATA_ROOT/bundle_manifest.json" ]]; then
  echo "runtime data bundle_manifest.json not found: $DATA_ROOT" >&2
  exit 2
fi
if [[ "$SUITE" == "starter" ]]; then
  TASKS="$SCRIPT_DIR/starter_agent_tasks.jsonl"
  GOLD="$SCRIPT_DIR/starter_gold_key.jsonl"
else
  TASKS="$SCRIPT_DIR/agent_tasks.jsonl"
  GOLD="$SCRIPT_DIR/gold_key.jsonl"
fi

"$PYTHON" "$REPO_ROOT/scripts/verify_public_mtts_v21_inputs.py" \
  --tasks "$TASKS" \
  --input-manifest "$SCRIPT_DIR/input_manifest.jsonl" \
  --input-root "$DATA_ROOT"
if [[ "$VERIFY_ONLY" -eq 1 ]]; then
  exit 0
fi
mkdir -p "$OUTPUT_ROOT"
OUTPUT_ROOT="$(cd "$OUTPUT_ROOT" && pwd)"
if ! command -v nanobot >/dev/null 2>&1; then
  echo "nanobot CLI is not on PATH" >&2
  exit 2
fi
if [[ ! -f "$CONFIG" ]]; then
  echo "Nanobot config not found: $CONFIG" >&2
  exit 2
fi
CONFIG="$(cd "$(dirname "$CONFIG")" && pwd)/$(basename "$CONFIG")"

if [[ -x "$REPO_ROOT/.venv/bin/python" ]] && "$REPO_ROOT/.venv/bin/python" -c 'import yaml' >/dev/null 2>&1; then
  PY="$REPO_ROOT/.venv/bin/python"
else
  VENV="$REPO_ROOT/.venv-public-mtts-runtime"
  if [[ ! -x "$VENV/bin/python" ]]; then
  "$PYTHON" -m venv "$VENV"
  "$VENV/bin/python" -m pip install -r "$SCRIPT_DIR/runtime-requirements.txt"
  fi
  PY="$VENV/bin/python"
  if ! "$PY" -c 'import yaml' >/dev/null 2>&1; then
    "$PY" -m pip install -r "$SCRIPT_DIR/runtime-requirements.txt"
  fi
fi

RUN_ID="public-mtts-v21-${SUITE}-baseline"
RUN_ARGS=(
  -m hybrid_benchmark.scripts.run_nanobot_pool
  --pool "$TASKS"
  --input-root "$DATA_ROOT"
  --source-manifest "$DATA_ROOT/bundle_manifest.json"
  --config "$CONFIG"
  --workspace "$OUTPUT_ROOT/workspace"
  --out "$OUTPUT_ROOT/results.jsonl"
  --run-id "$RUN_ID"
  --manifest "$OUTPUT_ROOT/experiment_manifest.json"
  --timeout-s "$TIMEOUT"
  --parallel-workers "$WORKERS"
  --incremental
)
if [[ "$RESUME" -eq 1 ]]; then
  RUN_ARGS+=(--resume)
fi

cd "$REPO_ROOT"
"$PY" "${RUN_ARGS[@]}"

if [[ ! -f "$OUTPUT_ROOT/scores.jsonl" ]]; then
  "$PY" -m hybrid_benchmark.scripts.evaluate_results \
    --agent-tasks "$TASKS" \
    --gold-key "$GOLD" \
    --results "$OUTPUT_ROOT/results.jsonl" \
    --manifest "$OUTPUT_ROOT/experiment_manifest.json" \
    --evaluation-manifest "$OUTPUT_ROOT/evaluation_manifest.json" \
    --out "$OUTPUT_ROOT/scores.jsonl"
fi

if [[ ! -f "$OUTPUT_ROOT/summary.md" ]]; then
  "$PY" -m hybrid_benchmark.scripts.summarize_results \
    --results "$OUTPUT_ROOT/results.jsonl" \
    --scores "$OUTPUT_ROOT/scores.jsonl" \
    --manifest "$OUTPUT_ROOT/experiment_manifest.json" \
    --evaluation-manifest "$OUTPUT_ROOT/evaluation_manifest.json" \
    --out "$OUTPUT_ROOT/summary.md"
fi

echo "completed: $OUTPUT_ROOT/summary.md"
