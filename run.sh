#!/usr/bin/env bash
# Code Explainer launcher.
# Usage: code-explainer [FOLDER]   -> the window (on FOLDER, or the last folder)
#        code-explainer --check    -> offline checks (no Docker or Claude needed)
set -euo pipefail
HERE="$(dirname "$(readlink -f "$0")")"
PY="${CODE_EXPLAINER_PYTHON:-python3}"
case "${1:-}" in
  --check) shift; QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-offscreen}" exec "$PY" "$HERE/_code_explainer_check.py" "$@" ;;
  *)       exec "$PY" "$HERE/code_explainer.py" "$@" ;;
esac
