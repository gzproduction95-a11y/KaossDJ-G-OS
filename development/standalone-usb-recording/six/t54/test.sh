set -eu
one(){
  local name=$1
  shift
  bash t54/env.sh "$@" >t54/proof/$name.log 2>&1 || { tail -6 t54/proof/$name.log; return 1; }
  tail -1 t54/proof/$name.log
}
for x in "$@";do
 case $x in
 baseline) one baseline releasecheck midi mcu beat stress six chain replay extra || continue;;
 accept) one accept releasecheck snap probe recovery read package || continue;;
 held) one held held54 combo timing assign || continue;;
 upgrade) one upgrade upgrade54 || continue;;
 btt|align) one "$x" releasecheck "$x" || continue;;
 *) one "$x" "$x" || continue;;
 esac
done
