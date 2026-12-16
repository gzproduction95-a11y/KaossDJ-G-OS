set -eu
cd "$(dirname "$0")/.."
source t52/env.sh
export F="$PWD/t55"
export PYTHONPATH="$F:$PWD/t54:$PWD/t53:$PYTHONPATH"
bash t5/control/env.sh -P "$F/run.py" "$@"
