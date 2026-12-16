"""Run heap 3 guard on the integrated optional DATA image in memory."""
from candidate51 import isolated,candidate
from dspaudit.data51 import cached,DATA
from t5.storage import qualify,spi
from unittest.mock import patch
from contextlib import redirect_stdout
from io import StringIO
from struct import unpack_from
from extract_dsp_region import extract_region
with isolated(),cached():
 b,c=candidate()
 print('optional pair',c.hashes[:2])
 assert 0xe00000+unpack_from('<I',extract_region(c.dsp,2,spi.layout.HEAP,4))[0]+1==DATA
 size=(spi.DSP_RAM_END-DATA)//1024
 assert size==16
 log=StringIO()
 with patch.object(spi,'DSP_RAM_START',DATA),redirect_stdout(log):
  qualify.check_heap(c.dsp)
 # The old fixture hardcodes 24 KiB in its prose, while using the selected
 # boundary for the actual guard. Print the actual length for this run.
 print(log.getvalue().replace('24 KiB guard',f'{size} KiB guard'),end='')
