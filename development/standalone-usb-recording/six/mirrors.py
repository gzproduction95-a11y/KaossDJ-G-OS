from build import *
from difflib import SequenceMatcher
app=next((ROOT/'固件交付/DualDeck-T2').glob('*.vsb')).read_bytes()[256:]
boot=base.read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
def matches():
 from collections import defaultdict
 hits=defaultdict(list)
 for a in range(0,len(boot)-31,2):hits[boot[a:a+32]].append(a)
 end=0
 for a in range(0,len(app)-31,2):
    if a<end:continue
    for b in hits.get(app[a:a+32],[]):
        n=32
        while a+n<len(app) and b+n<len(boot) and boot[b+n]==app[a+n]:n+=1
        if n>44:
            print(hex(0x5000+a),hex(0x5000+a+n),hex(b),n)
            end=a+n
if __name__=='__main__':matches()
