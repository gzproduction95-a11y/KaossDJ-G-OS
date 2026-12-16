#!/bin/bash
set -eu
cd "$(dirname "$0")"
root="$(cd ../../../.. && pwd)"
bt="$root/离线研究/BTT短时复核/BF527"
export PYTHONPATH="$PWD/..:$bt:$root/效果器分析/效果引擎:$root/standalone-usb-recording/six:$root/standalone-usb-recording/beat:$root/standalone-usb-recording:$root/离线研究/T1后续:$root/离线研究/独立模式联测:${KDJ_DEPS:-/tmp/kaoss-bridge.LT6BqjFs/deps}:${PYTHONPATH:-}"
export PCM="${PCM:-$bt/build/samples.pcm}"
exec "${PYTHON:-/opt/homebrew/bin/python3.12}" -B -u "$@"
