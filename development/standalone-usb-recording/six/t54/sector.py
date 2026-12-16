from build54 import *
with isolated():
 b,c=candidate()
 for i,a in enumerate(pair.sectors(c.dsp)[:6]):
    print(i,hex(a),a in pair.service.differences(pair.service.FACTORY,c.dsp))
