import os,subprocess,tempfile
from pathlib import Path
from extract_dsp_region import extract_region
from sys import argv
ref=Path(__file__).resolve().parents[3]/'固件交付/KaossDJ-G-2.0.3/KaossDJ-G_DS203.bin'
for pair in argv[1:]:
    pc,size=(int(s,16) for s in pair.split('/'))
    raw=extract_region(ref.read_bytes(),2,pc,size)
    with tempfile.NamedTemporaryFile() as f:
        f.write(raw);f.flush()
        subprocess.run([os.environ['KDJ_OBJDUMP'],'-b','binary','-m','bfin','-D','--adjust-vma='+hex(pc),f.name],check=True)
