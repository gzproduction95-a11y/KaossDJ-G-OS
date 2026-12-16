"""Run the selected test against the T5.5 candidate, including unchanged T5.4 tests."""
import runpy,sys
from pathlib import Path
import build55
name=sys.argv.pop(1)
base=Path(__file__).resolve().parent
source=base/(name+'.py')
if not source.exists():source=base.parent/'t54'/(name+'.py')
with build55.use55():
    runpy.run_path(str(source),run_name='__main__')
