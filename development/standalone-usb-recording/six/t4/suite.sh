#!/bin/bash
cd "$(dirname "$0")" || exit 1
mkdir -p logs
failed=0
for suite in "$@"; do
 case "$suite" in
  mcu|beat|stress|chain|replay|extra|six|snap|final|reopen) driver=(validate.py "$suite");;
  ui|probe|qualify|package|relay|full) driver=("test_$suite.py");;
  *) exit 2;;
 esac
 if bash env.sh "${driver[@]}" >"logs/$suite.log" 2>&1; then
   echo "$suite PASS"; tail -2 "logs/$suite.log"
 else
   echo "$suite FAIL $?"; tail -12 "logs/$suite.log"; failed=1
 fi
done
exit "$failed"
