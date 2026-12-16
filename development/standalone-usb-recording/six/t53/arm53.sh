set -eu
source t52/env.sh
export K53="$PWD/t53"
export PYTHONPATH="$K53:$PYTHONPATH"
function run_test {
  local file=$1
  local log=$2
  shift 2
  bash t5/control/env.sh -P "$K53/$file.py" "$@" >"$K53/proof/$log.log" 2>&1 || { tail -8 "$K53/proof/$log.log"; return 1; }
  tail -1 "$K53/proof/$log.log"
}
fail=0
run_test pressure53 pressure || fail=1
run_test releasecheck panels panel busy raw || fail=1
run_test releasecheck baseline midi mcu beat stress six chain replay extra || fail=1
run_test releasecheck accept snap probe recovery read package || fail=1
run_test held53 held combo timing assign || fail=1
run_test upgrade53 upgrade || fail=1
run_test releasecheck btt btt || fail=1
exit $fail
