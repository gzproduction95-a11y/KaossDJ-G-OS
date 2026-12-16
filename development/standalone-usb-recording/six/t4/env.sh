#!/bin/bash
set -e
cd "$(dirname "${BASH_SOURCE[0]}")"
export T4_HOME="$PWD"
R="$(cd ../../.. && pwd)"
export PYTHONPATH="$PWD:$PWD/..:$PWD/../../beat:$PWD/../..:$R/离线研究/T1后续:$R/离线研究/独立模式联测:${KDJ_DEPS:-/tmp/kaoss-bridge.LT6BqjFs/deps}:${PYTHONPATH:-}"
export PYTHONDONTWRITEBYTECODE=1
export PYTHON="${PYTHON:-/opt/homebrew/bin/python3.12}"
if [ "${BASH_SOURCE[0]}" = "$0" ]; then exec "$PYTHON" -B -u "$@"; fi
