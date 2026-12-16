#!/bin/bash
set -eu
cd "$(dirname "$0")"
r="$(cd ../../../.. && pwd)"
export PYTHONPATH="$PWD:$r/standalone-usb-recording/six/t4:$r/standalone-usb-recording/six/t4/fx:$r/standalone-usb-recording/six:$r/standalone-usb-recording/beat:$r/standalone-usb-recording:$r/效果器分析/效果引擎:$r/离线研究/T1后续:$r/离线研究/独立模式联测:${KDJ_DEPS:-/tmp/kaoss-bridge.LT6BqjFs/deps}:${PYTHONPATH:-}"
exec "${PYTHON:-/opt/homebrew/bin/python3.12}" -B -u "$@"
