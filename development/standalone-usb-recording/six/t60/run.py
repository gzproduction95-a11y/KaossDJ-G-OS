"""Run tests using the 2.0.3 overlay, inheriting the T5.8 monitor protocol."""
from pathlib import Path
import runpy
import sys
import build60
root=Path(__file__).resolve().parent
name=sys.argv.pop(1)
src=next(f for p in (root,root.parent/'t59',root.parent/'t58',root.parent/'t54')
         if (f:=p/(name+'.py')).is_file())
with build60.use60():
    runpy.run_path(str(src),run_name='__main__')
