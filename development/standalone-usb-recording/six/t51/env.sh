#!/bin/bash
# Source from an existing shell. All generated files stay in the project.
if [ -n "${ZSH_VERSION:-}" ]; then K51="$(dirname "${(%):-%x}")"; else K51="$(dirname "${BASH_SOURCE[0]}")"; fi
export K51="$(cd "$K51" && pwd)"
export KDJ_DEPS="$K51/work/deps"
export KDJ_SIM="$K51/work/tools/run"
export KDJ_AS="$K51/work/tools/as-new"
export KDJ_OBJCOPY="$K51/work/tools/objcopy"
export KDJ_OBJDUMP="$K51/work/tools/objdump"
export PYTHONPATH="$K51:$K51/control:$KDJ_DEPS:${PYTHONPATH:-}"
export KDJ_DUMP="$KDJ_OBJDUMP"
