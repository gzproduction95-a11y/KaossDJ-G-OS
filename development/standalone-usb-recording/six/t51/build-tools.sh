#!/bin/bash
set -eu
cd "$(dirname "$0")/work"
case "$1" in
sim)
  tarball=gdb-15.2
  sha=83350ccd35b5b5a0cba6b334c41294ea968158c573940904f00b92f76345314d
  jobs=all-sim
  ;;
bin)
  tarball=binutils-2.42
  sha=f6e4d41fd5fc778b06b7891457b3620da5ecea1006c6a4a41ae998109f85a800
  jobs="all-gas all-binutils"
  ;;
*) exit 2;;
esac
echo "$sha  $tarball.tar.xz.mirror" | shasum -a 256 -c -
if [ ! -e "$tarball/.prepared" ]; then
  tar -xf "$tarball.tar.xz.mirror"
  if [ "$1" = sim ]; then
     patch -d "$tarball" -p1 < ../../../dsp_gain_reconstruction_sim.patch
  fi
  touch "$tarball/.prepared"
fi
mkdir -p "$1obj"
cd "$1obj"
if [ ! -f Makefile ]; then
    "../$tarball/configure" --target=bfin-elf --disable-gdb --disable-gdbserver --disable-gprof --disable-gprofng --disable-nls --disable-werror --without-zstd --with-system-zlib CFLAGS="-O2 -g0"
fi
make -j6 MAKEINFO=true $jobs
mkdir -p ../tools
if [ "$1" = sim ]; then
    cp -p sim/bfin/run ../tools/run
else
    cp -p gas/as-new binutils/objcopy binutils/objdump ../tools/
fi
