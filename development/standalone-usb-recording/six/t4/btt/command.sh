#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
root="$(cd ../../../.. && pwd)"
export PYTHONPATH="$root/standalone-usb-recording/six/t4:$root/standalone-usb-recording/six/t33:$root/standalone-usb-recording/six:$root/standalone-usb-recording/beat:$root/standalone-usb-recording:$root/离线研究/T1后续:$root/离线研究/独立模式联测:${KDJ_DEPS:-/tmp/kaoss-bridge.LT6BqjFs/deps}"
exec "${PYTHON:-/opt/homebrew/bin/python3.12}" -B -u "$@"
