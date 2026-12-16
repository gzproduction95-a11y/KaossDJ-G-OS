from build53 import T51,contextmanager,replace,patch,sha256,pair,isr,Path,assemble,pack_into,factory_word_sum,uart
from t5.panel.dsp import controller
from t5.panel import link
from t5.storage import release,spi
from t52 import blink
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from integrated import direct_jump,extract_region,thumb_branch
import integrated,history,candidate51,tempo52
HOME=Path(__file__).resolve().parent
T53=T51.parent/'DualDeck-T5.3'
OLD=next(T53.glob('*.bin')).read_bytes()
assert sha256(OLD).hexdigest()=='f44c7f17ae0865ea9b29c76d415f6f51981c430fee3156783a0ac839ea9bc45c'
def boot(v,event):
    v,code=link.relocate(v,event,link.CODE,0x200049bc,link.READY)
    code=code.ljust((len(code)+3)&~3,b'\0')
    global ext
    ext=link.CODE+len(code)+1
    code+=assemble(HOME/'pages.S')
    print('panel+pages',len(code))
    assert len(code)<=1612
    st=bytearray(52); st[2:4]=b'@@';st[4:12]=bytes([52,34,14,1,75,42,63,48]);st[30]=st[34]=64
    return v,code.ljust(1612,b'\0')+st
def ui(v):
    g=assemble(HOME/'gates.S',('EXTENSION='+hex(ext),))
    assert len(g)<=68 and not any(g[32:36]),g.hex()
    out=bytearray(v)
    def put(a,b):
        i=a-0x4f00
        out[i:i+len(b)]=b
    for a,n in [(0x6cfe,2),(0x6d04,4)]:put(a,spi.service.T33[a-0x4f00:a+n-0x4f00])
    put(0xe270,g[:32]);put(0xe294,g[36:].ljust(32,b'\0'))
    put(0xe334,thumb_branch(0xe334,0xe270))
    put(0xf248,thumb_branch(0xf248,0xe294))
    return uart(bytes(out))
@contextmanager
def isolated():
    normal=pair.sectors
    def union(target,prior=spi.T4_BIN):
        return tuple(sorted(set(normal(target,prior))|set(normal(OLD))))
    with patch.object(pair,'sectors',union),patch.object(link,'HERE',HOME),patch.object(release,'boot_image',boot):
        yield
def candidate():
    base=spi.layout.OLD
    with TemporaryDirectory() as tmp:
        p=Path(tmp)
        (p/'controller.S').write_text((HOME/'controller.S').read_text()+history.primer()+'\n.balign 4\n')
        with patch.object(controller,'HERE',p):
            ctl=controller.assemble(0xe79100)
    blocks={history.HEAD:8,controller.STATE:40,isr.BASE:history.dispatch(),ctl.base:ctl.payload}
    patches={a:extract_region(base,2,a,n) for a,n in isr.LEGACY_T4_SITES.items()}
    tr=patches[0xadee8c]+direct_jump(0xe79108,0xadee94)
    patches[0xe79100]=tr.ljust(2640,b'\0')
    patches[0xadee8c]=direct_jump(0xadee8c,ctl.stock_load)+bytes(4)
    for a in isr.ROUTES:patches[a]=isr.route_patch(isr.BASE)
    patches[controller.UART]=direct_jump(controller.UART,ctl.uart)
    patches[controller.WORKER]=controller._jump(ctl.worker)
    with patch.object(integrated,'HERE',HOME):
        probe=integrated.build_probe(bytearray(base))
    assert len(probe)<=476
    patches[0xe7a000]=probe.ljust(476,b'\0')
    import dsp_r9_layout as layout
    def split(addr,size):
        data=patches.pop(addr); pos=spi.BASE_STREAM["entries"][1]["header_offset"]
        total=0
        while pos<spi.FINAL_AT:
            flags,a,n,_=layout.BLACKFIN_HEADER.unpack_from(spi.T4_BIN,pos)
            x,y=max(addr,a),min(addr+size,a+n)
            if y>x and not flags&0x9100:
                patches[x]=data[x-addr:y-addr];total+=y-x
            pos+=16+(0 if flags&layout.BLACKFIN_FILL else n)
        assert total==size,(addr,total)
    split(0xe79100,2640);split(0xe7a000,476)
    c=release.build(blocks,patches)
    v=ui(tempo52.patch(blink.patch(candidate51.tx_patch(candidate51.tempo_patch(c.vsb)))))
    pair.verify(v,c.dsp,OLD)
    return SimpleNamespace(blocks=blocks,patches=patches),replace(c,vsb=v)
if __name__=='__main__':
    with isolated():
        b,c=candidate()
        print(c.hashes,len(pair.sectors(c.dsp)))
