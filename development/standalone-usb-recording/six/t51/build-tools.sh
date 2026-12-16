#!/bin/bash
# Build local Blackfin tools from the pinned upstream archives.
set -eu
root="$(cd "$(dirname "$0")" && pwd)"
mode="${1:-}"
case "$mode" in
sim)
  version=gdb-15.2
  hash=83350ccd35b5b5a0cba6b334c41294ea968158c573940904f00b92f76345314d
  targets=(all-sim)
  ;;
bin)
  version=binutils-2.42
  hash=f6e4d41fd5fc778b06b7891457b3620da5ecea1006c6a4a41ae998109f85a800
  targets=(all-gas all-binutils)
  ;;
*)
  printf '%s\n' 'Usage: bash build-tools.sh sim|bin [upstream archive.tar.xz]' >&2
  exit 2
  ;;
esac
archive="${2:-$root/work/$version.tar.xz.mirror}"
archive="$(cd "$(dirname "$archive")" && pwd)/$(basename "$archive")"
printf '%s  %s\n' "$hash" "$archive" | shasum -a 256 -c -
work="$root/work"
mkdir -p "$work"
cd "$work"
if [ ! -e "$version/.prepared" ]; then
  # Failed extraction or patching must never alter a previous working tree.
  unpacked=$(mktemp -d "$work/.unpack.XXXXXX")
  tar -xf "$archive" -C "$unpacked"
  if [ "$mode" = sim ]; then
    patch -d "$unpacked/$version" -p1 < "$root/../../dsp_gain_reconstruction_sim.patch"
  fi
  touch "$unpacked/$version/.prepared"
  if [ -e "$version" ]; then
    printf '%s\n' "An untracked source directory already exists at $work/$version. Move it before rebuilding." >&2
    exit 1
  fi
  mv "$unpacked/$version" "$version"
  rmdir "$unpacked"
fi
mkdir -p "$work/${mode}obj"
cd "$work/${mode}obj"
if [ ! -f Makefile ]; then
  "../$version/configure" --target=bfin-elf --disable-gdb --disable-gdbserver --disable-gprof --disable-gprofng --disable-nls --disable-werror --without-zstd --with-system-zlib CFLAGS="-O2 -g0"
fi
make -j"${KDJ_BUILD_JOBS:-4}" MAKEINFO=true "${targets[@]}"
mkdir -p "$work/tools"
if [ "$mode" = sim ]; then
  cp -p sim/bfin/run "$work/tools/run"
else
  cp -p gas/as-new binutils/objcopy binutils/objdump "$work/tools/"
fi
