from independent import *
def sample(n,count,trigger=False):
 g=image()
 g[0x50000]=player(True); g[0x100000]=make_input(count*2)
 ctl=setup()+prepare(n,106,116)
 if not trigger:ctl+=xy(106,116,False)
 ctl+=C.constant(0,0x100000)+C.constant(1,count)+C.constant(2,0x4000000)+C.call(0x50000)
 locs=[(DATA+off,120) for off in (0x20b0,0x244c)]
 result=run(g,ctl+C.readout(locs)+C.halfwords(0x6000,C.HALT),30000000)
 print(n,count,trigger,[hex(x) for x, in iter_unpack('<I',result) if SLOTS[0]<=x<SLOTS[1]+768000])
if __name__=='__main__':
 for n in (66,77,80,83):
    for i,s in ((1,False),(96,False),(96,True)):sample(n,i,s)
