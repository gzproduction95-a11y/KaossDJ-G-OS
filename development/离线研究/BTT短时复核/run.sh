#!/bin/bash
set -eu
cd "$(dirname "$0")"
src="${1:-/private/tmp/kdjtempo.QYEqbDRd/btt}"
test "$(git -C "$src" rev-parse HEAD)" = c039090f1af771092d95c3ffc402e557940f7384
test -z "$(git -C "$src" diff HEAD -- BTT.h src)"
tmp="$(mktemp -d)"
sed -n '/for (int style=/,/for(int mode=/{ /for(int mode=/!p; }' ../节拍与输入/hold.c > "$tmp/hold_vectors.inc"
clang -O2 -I"$src" -I"$tmp" bench.c "$src"/src/*.c -o "$tmp/bench"
"$tmp/bench" > scores.csv
