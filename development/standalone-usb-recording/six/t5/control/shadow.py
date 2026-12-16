"""Second independent factory control instance. Test target and relocation records.
All addresses are BF527 virtual fixture addresses pending SDRAM validation.
"""
from inspectmap import possible
from verify_fx import C,engine,d,fx,load,raw,asm,run,make_input
from extract_dsp_region import extract_region
from struct import pack,unpack_from,iter_unpack
from functools import lru_cache
from side import call,direct_jump
fx.SUPPORTED_STOCK=tuple(range(45))
DATA=0xcc0000
WORK=0xcc4000
GLOBAL=0xcc8000
TABLE=0xcc9000
TAIL=0xf60000
SLOTS=(0xb30000,0xbeb800,0xea4000,0x4f231c)
SHIFT=0x200000
SEGMENTS=((0xad4fda,0xad5928),(0xadca38,0xadf1d6),(0xafeda4,0xaffdc4),(0xb15000,0xb27150),(0xb05000,0xb15000),(0xb0079c,0xb00cd8),(0xad69fc,0xad6a42))
RODATA=((0xe80000,0xcd0400,0x3000),(0xe9c538,0xcd0200,0x130),(0xe9b7c8,0xcccB00,0x558),(0xe90000,0xccd100,0x3000))
def new(addr):
    if 0xad69fc<=addr<0xad6a42:return addr+0x1fd000
    if addr==0xffa0844c:return 0xcc9050
    if 0xb15000<=addr<0xb27150:return addr+0x193000
    if 0xb00000<=addr<0xb15000 and any(a<=addr<z for a,z in SEGMENTS):return addr+0x1e0000
    if any(a<=addr<z for a,z in SEGMENTS):return addr+SHIFT
    for a,b,n in [*RODATA,(0xff800000,DATA,0x3fa0),(0xff900000,WORK,0x1400),(0xe93800,GLOBAL,0x4b0),(0x5adb1c,TAIL,384000)]:
        if a<=addr<a+n:return b+(addr-a)
    return addr

@lru_cache(None)
def code():
    transformed={}
    for a,b in SEGMENTS:
        original=extract_region(raw,2,a,b-a)
        stage=bytearray(original)
        def put(addr,data,count=None):
            if count is None:count=len(data)
            assert a<=addr<=b-count and len(data)<=count
            stage[addr-a:addr-a+count]=data.ljust(count,b'\0')
        for site,v in possible():
            if not a<=site<b or new(v)==v:continue
            op,lo,hi,up=unpack_from('<4H',stage,site-a)
            value=new(v)
            put(site,pack("<4H",op,value&65535,hi,value>>16))
        # Resolve the compiler's 24-bit relative inter-function branches only.
        from inspectmap import listing
        import re
        for place,mode,target in re.findall(r'\s([a-f0-9]+):[^\n]*?\b(CALL|JUMP.L) 0x0x([a-f0-9]+);',listing(a,b-a)):
            pc,t=int(place,16),int(target,16)
            # Literal coefficients and raw function-pointer tables can also
            # decode as long branches. Exclude every non-executable target.
            if not (4<=t<0x3100 or 0xad3a60<=t<0xb27150 or 0xe80000<=t<0xea1754):continue
            method=call if mode=='CALL' else direct_jump
            assert original[pc-a:pc-a+4]==method(pc,t)
            put(pc,method(new(pc),new(t)))
        if a==0xad4fda:
            # The second instance does not own the two input decks.
            for pc in [0xad55ee,0xad55f4]:put(pc,bytes(4))
            put(0xad50c8,asm(".text\n"+load("P1",TABLE)+" [--SP]=P0; P0=R0; P1=P1+(P0<<2); R0=[P1]; P0=[SP++]; RTS;\n")[:20],22)
        elif a==0xadca38:
            # Load the factory backing address of each callback/table instead
            # of moving it into the only L1 overlay (owned by native stage).
            for pc in (0xade8d4,0xade936):put(pc,asm('.text\n R7=R1;\n')[:2])
            for pc in (0xade8e4,0xade948):put(pc,bytes(2))
            # No old graph on the detached stage. Clear only its private banks.
            put(0xadef4e,asm('.text\n R0=0;\n')[:2])
            put(0xade9e2,bytes(4))
        if a in (0xb05000,0xb15000):
            for i in range(0,len(stage),4):
                v,=unpack_from('<I',original,i)
                if v%2==0 and 0xb05000<=v<0xb27150 and (stage[i:i+4]==original[i:i+4] or 0xb0e700<=a+i<0xb0eabc or 0xb1effc<=a+i<0xb1f14c):
                    stage[i:i+4]=pack('<I',new(v))
        transformed[new(a)]=bytes(stage)
    for a,b,n in RODATA:
        transformed[b]=b''.join(pack('<I',new(v) if a==0xe9c538 or any(x<=v<y for x,y in SEGMENTS) else v) for v, in iter_unpack('<I',extract_region(raw,2,a,n)))
    desc=bytearray()
    for i in range(45):
        words=list(unpack_from('<13I',engine.descriptor(i)))
        desc+=pack('<13I',*(v if j<=3 or 6<=j<=7 else new(v) for j,v in enumerate(words)))
    transformed[0xccc000]=pack('<45I',*(0xccc100+52*i for i in range(45)))
    transformed[0xccc100]=desc
    return transformed

def indices(num):
    recipe=engine.preset(num)
    ids=[recipe[fx.FIRST+j*fx.STRIDE] for j in range(5)]
    used=0
    slots=[0]*5
    for j in sorted(range(5),key=lambda i:ids[i]!=37):
        idx=ids[j]
        if any(engine.descriptor(idx)[5:7]):
            slots[j]=used
            used+=2 if idx==37 else 1
    assert used<=4
    return slots,used
def map_slots(num):
    return [SLOTS[i] for i in indices(num)[0]]
def correction(num):
    return fx.absolute_write(WORK+0x368+2*520+0x14,((SLOTS[3]-SLOTS[2])//2)&0xffffffff) if num==79 else b''
def image():
    graph={a:bytearray(b) for a,b in engine.fixture.sections.items()}
    graph[4]=bytearray(extract_region(raw,2,4,0x1ffc))
    put=d.prepare_graph(graph)
    graph[0xcc9050]=fx.absolute_write(DATA+0x1f10,0)+C.halfwords(0x0010)
    put(0xffa0844c,fx.absolute_write(0xff801f10,0)+C.halfwords(0x0010))
    graph.update(code())
    graph[DATA]=bytearray(graph[0xff800000])
    graph[WORK]=bytearray(graph[0xff900000])
    for off in (0xac,0xb0,0xbc,0xc0):graph[WORK][off:off+4]=pack("<I",new(unpack_from("<I",graph[WORK],off)[0]))
    graph[GLOBAL]=bytearray(graph[0xe80000][0x13800:0x13cb0])
    graph[TABLE]=pack('<5I',*map_slots(1))
    for i in (0,1,2):
        addr=0x70+4*i
        unpacked=unpack_from('<I',graph[GLOBAL],addr)[0]
        graph[GLOBAL][addr:addr+4]=pack('<I',new(unpacked))
    graph[GLOBAL][0x80:0x84]=pack("<I",0xccc000)
    graph[GLOBAL][0x96:0x98]=pack("<H",12000)
    return graph
def setup():
    return C.constant(14,C.STACK-128)+C.call(0xad517c)+C.call(0xadebda)+C.call(0xffa09db0,12000)+C.call(new(0xad517c))+C.call(new(0xadebda))
def xy(x,y,pressed=True,alias=new):
    return C.constant(0,516*x)+C.constant(1,516*y)+C.constant(2,65535 if pressed else 0)+C.call(alias(0xade58e))
def prepare(num,x,y,depth=127):
    c=b''
    for j,p in enumerate(map_slots(num)):
        c+=fx.absolute_write(TABLE+4*j,p)
        for off in (12,20):c+=fx.absolute_write(WORK+0xd90+j*40+off,p)
    return c+C.call(new(0xadee8c),num-1)+xy(x,y)+C.call(new(0xade4aa),depth)+correction(num)
if __name__=='__main__':
    import sys
    n=int(sys.argv[1]) if len(sys.argv)>1 else 52
    g=image()
    c=setup()+prepare(n,106,116)
    c+=C.readout(((GLOBAL+0xb0,20),(WORK+0x90,12),(DATA+0x83c,40)))+C.halfwords(0x6000,C.HALT)
    print(hex(n),[hex(v) for v, in iter_unpack('<I',run(g,c))])
