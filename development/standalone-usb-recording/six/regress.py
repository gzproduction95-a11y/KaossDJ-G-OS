"""Use the same T3 pair for every sub-suite. Never invoke a release script."""
from candidate import *
import runpy
checks={'beat':'check_beat','mcu':'check','chain':'chain','stress':'stress','replay':'replay'}
with patch.object(beat,'build',build6),patch.object(beat,'link',link):
    runpy.run_path(str(beat.HERE/(checks[sys.argv[1]]+'.py')),run_name='__main__')
