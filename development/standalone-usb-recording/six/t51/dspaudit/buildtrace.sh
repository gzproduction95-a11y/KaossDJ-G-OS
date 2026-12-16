#!/bin/bash
set -eu
cd "$(dirname "$0")"
here="$PWD"
cd ../work/simobj/sim
python3 -B - <<'PY' | gcc -DHAVE_CONFIG_H -I. -I../../gdb-15.2/sim -I../../gdb-15.2/gnulib/import -I../gnulib/import -I../../gdb-15.2 -I../../gdb-15.2/include -I../bfd -I.. -Ibfin -I../../gdb-15.2/sim/bfin -DWITH_HW=1 -DHAVE_DV_SOCKSER -DDEFAULT_INLINE=0 -I../../gdb-15.2/sim/common -DSIM_TOPDIR_BUILD -O2 -g0 -c -o "$here/trace.o" -xc -
from pathlib import Path
s=Path('../../gdb-15.2/sim/bfin/bfin-sim.c').read_text()
i=s.index('/* All immediate fields')
s=s[:i]+r'''
static unsigned audit;
static void probe(unsigned pc,unsigned addr,unsigned sz,unsigned kind,unsigned val) {
 if (kind == exec_map) return;
 if (addr == 0x5ff00 && kind == write_map) { audit=val; fprintf(stderr, "marker %d\n",audit); return; }
 if (!audit) return;
 if (audit==1 && addr>=0x030000 && addr<0xffffff && !(addr>=0xe80000 && addr<0xea3000)) return;
 if (audit==1 && kind != write_map) return;
 fprintf(stderr, "%08x %08x %u %c %08x\n",pc,addr,sz,kind==write_map?'w':'r',val);
}
#undef BFIN_TRACE_CORE
#define BFIN_TRACE_CORE(cpu, addr, size, map, val) probe(PCREG,addr,size,map,val)
''' + s[i:]
print(s)
PY
gcc -O2 -g0 -o "$here/trace-run" bfin/nrun.o "$here/trace.o" bfin/libsim.a ../bfd/.libs/libbfd.a ../opcodes/.libs/libopcodes.a ../libiberty/libiberty.a ../gnulib/import/libgnu.a -ldl -lz -ltermcap
"$here/trace-run" --version
