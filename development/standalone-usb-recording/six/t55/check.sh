set -eu
cd "$(dirname "$0")/.."
for item in "$@";do
  case "$item" in
   delta) set -- build55;;
   base) set -- releasecheck midi mcu beat stress six chain replay extra;;
   accept) set -- releasecheck snap probe recovery read package;;
   held) set -- held54 combo timing assign;;
   *) set -- "$item";;
  esac
  logfile="t55/proof/$item.log"
  bash t55/env.sh "$@" >"$logfile" 2>&1 || { tail -14 "$logfile";exit 1; }
  tail -1 "$logfile"
done
