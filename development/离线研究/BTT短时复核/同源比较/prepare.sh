#!/bin/bash
set -eu
cd "$(dirname "$0")"
src="${1:-/private/tmp/kdjtempo.QYEqbDRd/btt}"
test "$(git -C "$src" rev-parse HEAD)" = c039090f1af771092d95c3ffc402e557940f7384
test -z "$(git -C "$src" diff HEAD -- BTT.h src)"
tmp="$(mktemp -d)"
echo "$tmp"
sed -n '/for (int style=/,/for(int mode=/{ /for(int mode=/!p; }' ../../节拍与输入/hold.c > "$tmp/hold_vectors.inc"
sed '/^static void test(/,/^}/c\
static void test(int,int,int,int,float *);
 /puts("group,type/d
 $i\
 return 0;
' ../bench.c > "$tmp/vectors.inc"
clang -O2 -I"$src" -I"$tmp" -I.. paired.c "$src"/src/*.c -o "$tmp/bench"
ffmpeg -v error -nostdin -i "$src/demos/offline/3_min_90_bpm.wav" -ar 12000 -ac 1 -f f32le "$tmp/source.f32"
"$tmp/bench" "$tmp/source.f32" "$tmp/samples.pcm" > btt.csv
wc -l btt.csv
shasum -a 256 "$tmp/samples.pcm" | cut -d' ' -f1 > pcm.sha256
