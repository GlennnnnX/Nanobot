#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ -n "${PYTHON:-}" ]]; then
  PYTHON_BIN="$PYTHON"
else
  PYTHON_BIN=""
  for candidate in \
    "/Library/Frameworks/Python.framework/Versions/3.13/bin/python3" \
    "python3"
  do
    if "$candidate" -c 'import pandas, yaml' >/dev/null 2>&1; then
      PYTHON_BIN="$candidate"
      break
    fi
  done
  if [[ -z "$PYTHON_BIN" ]]; then
    echo "No Python interpreter with pandas and yaml was found. Set PYTHON=/path/to/python and retry." >&2
    exit 1
  fi
fi

cd "$ROOT"
exec "$PYTHON_BIN" -m scripts.bootstrap_public_benchmarks --root "$ROOT" --python-bin "$PYTHON_BIN" "$@"
