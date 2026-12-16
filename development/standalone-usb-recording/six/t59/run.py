"""Run tests on a rebuilt 2.0.2 pair. Reuse physical panel/host ABI 0x58."""
from pathlib import Path
import runpy
import sys
import build59

root = Path(__file__).resolve().parent
name = sys.argv.pop(1)
src = next(f for p in (root,root.parent/'t58',root.parent/'t54')
           if (f := p/(name+'.py')).is_file())
from contextlib import nullcontext
with (nullcontext() if name=='build59' else build59.use59()):
    runpy.run_path(str(src), run_name='__main__')
