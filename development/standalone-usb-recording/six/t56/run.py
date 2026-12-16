"""Run the selected test against the T5.6 candidate, including unchanged T5.4 tests."""
import runpy,sys
from pathlib import Path
import build56
name=sys.argv.pop(1)
base=Path(__file__).resolve().parent
source=base/(name+'.py')
if not source.exists():source=base.parent/'t54'/(name+'.py')
with build56.use56():
    runpy.run_path(str(source),run_name='__main__')
