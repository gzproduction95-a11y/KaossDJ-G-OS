from pathlib import Path
from check_recording import assemble
d=Path(__file__).parent
s=assemble(d/'save.S')
print(len(s),hex(0x5a58+len(s)),hex(0x5a58+s.index(b'INI6')+4))
print(len(assemble(d/'load.S',('INIT_ADDR=0x20005b71',))))
