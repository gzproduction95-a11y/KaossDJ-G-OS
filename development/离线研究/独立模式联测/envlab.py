"""Tools for desktop tests. No updater, device descriptor writes, or hardware handles."""
from pathlib import Path
import os,sys
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path[:0]=[str(ROOT/'standalone-usb-recording'),str(HERE.parent/'六路播放与耳机')]
SIM=os.environ.get('KDJ_SIM','/tmp/kaoss-gdb-sim.9xq0c4pa/run-target-signext')
ASM=os.environ.get('KDJ_AS','/tmp/kaoss-gdb-sim.9xq0c4pa/gas-build/gas/as-new')
OBJCOPY=os.environ.get('KDJ_OBJCOPY','/tmp/kaoss-bfin.WC3WNCzc/obj/binutils/objcopy')
