#!/bin/bash
set -eu
D="$(cd "$(dirname "$0")" && pwd)"
cd "$1" # scratch with btt and aubio checkouts
flags=(-O2 -Ibtt -Iaubio/src -DHAVE_STDLIB_H -DHAVE_STDIO_H -DHAVE_MATH_H -DHAVE_STRING_H -DHAVE_COMPLEX_H -DHAVE_LIMITS_H -DHAVE_ERRNO_H -DHAVE_STDARG_H -DHAVE_C99_VARARGS_MACROS)
clang "${flags[@]}" -c "$D/compare.c" -o compare.o
clang "${flags[@]}" -Dmalloc=count_malloc -Dcalloc=count_calloc btt/src/*.c aubio/src/{tempo/*.c,spectral/{phasevoc,fft,ooura_fft8g,specdesc,statistics}.c,onset/peakpicker.c,temporal/*.c,utils/{hist,scale,log,strutils}.c,{fvec,cvec,lvec,fmat,mathutils,musicutils,vecutils}.c} compare.o -o compare
./compare
