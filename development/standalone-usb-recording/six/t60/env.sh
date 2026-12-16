#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
source t52/env.sh
export F="$PWD/t60"
export PYTHONPATH="$F:$PWD/t59:$PWD/t58:$PWD/t57:$PWD/t56:$PWD/t55:$PWD/t54:$PWD/t53:$PYTHONPATH"
bash t5/control/env.sh -P "$F/run.py" "$@"
