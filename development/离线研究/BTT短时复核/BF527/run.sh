#!/bin/bash
# All tests are offline. Never run the updater or access hardware.
set -euo pipefail
cd "$(dirname "$0")"
root="$(cd ../../.. && pwd)"
export PYTHON="${PYTHON:-/opt/homebrew/bin/python3.12}"
export PYTHONPATH="$root/standalone-usb-recording/six:$root/standalone-usb-recording/beat:$root/standalone-usb-recording:$root/离线研究/T1后续:$root/离线研究/独立模式联测:${KDJ_DEPS:-/tmp/kaoss-bridge.LT6BqjFs/deps}:${PYTHONPATH:-}"
export PCM="${PCM:-$PWD/build/samples.pcm}"
mkdir -p build
case "${1:-host}" in
 host)
  "$PYTHON" -B tables.py
  bash host.sh >metrics.log
  "$PYTHON" -B compare.py >compare.log
  cat compare.log ;;
 dsp)
  bash dsp.sh
  for test in extremes budget pool;do "$PYTHON" -B "$test.py" >"$test.log";done
  "$PYTHON" -B check_score.py >score.log
  cat score.log perf.log budget.log pool.log ;;
 audit) "$PYTHON" -B audit.py ;;
 panel)
  "$PYTHON" -B -u panel.py >panel.log
  cat panel.log ;;
 *) exit 2 ;;
esac
