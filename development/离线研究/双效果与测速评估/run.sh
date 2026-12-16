#!/bin/bash
# Read-only evaluation, separate from the updater.
set -eu
cd "$(dirname "$0")"
root="$(cd ../.. && pwd)"
bt="$root/离线研究/BTT短时复核/BF527"
export PYTHONPATH="$bt:$root/效果器分析/效果引擎:$root/standalone-usb-recording/six:$root/standalone-usb-recording/beat:$root/standalone-usb-recording:$root/离线研究/T1后续:$root/离线研究/独立模式联测:${KDJ_DEPS:-/tmp/kaoss-bridge.LT6BqjFs/deps}:${PYTHONPATH:-}"
export PCM="${PCM:-$bt/build/samples.pcm}"
p="${PYTHON:-/opt/homebrew/bin/python3.12}"
test "$(shasum -a 256 "$PCM" | cut -c 1-64)" = "$(tr -d '[:space:]' < "$bt/../同源比较/pcm.sha256")"
case "${1:-audit}" in
  all)
    "$p" -B storage.py >storage.log
    "$p" -B -u evaluate.py compare >combined.log
    "$p" -B -u evaluate.py audio >audio.log
    "$p" -B -u stress.py >stress.log ;;
  audit) ;;
  *) exit 2 ;;
esac
"$p" -B audit_results.py
