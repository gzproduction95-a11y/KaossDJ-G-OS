"""Deliberate producer overruns in the same desktop USB model as resident_probe."""
from resident_probe import (ROOT,RELEASE_VSB,RELEASE_BIN,read_boot,Session,STAGE_SECTOR,STOCK,AUTO_DELAY,
    duplex_configuration,interface,adapter,resident,Stream,playback_packet,read,SLOTS,META,call,can_accept,writer,TAIL,WORK,WIRE)
from aux_wire import match

def check():
    folder=ROOT/'固件交付/KDP8-R10.3'
    app=(folder/RELEASE_VSB).read_bytes()
    spi=(folder/RELEASE_BIN).read_bytes()
    boot=read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    stage=spi[STAGE_SECTOR:STAGE_SECTOR+3440]
    stock=STOCK.read_bytes()[256:]
    image=resident()
    for guard in (False,True):
        s=Session(stock,app[256:],boot,stage,delay=AUTO_DELAY,external_image=spi,configuration=duplex_configuration(stock))
        c=s.cpu
        verify=adapter(c,image)
        seed=s.start()
        interface(s,True)
        s.ack(seed,2);s.ack(seed,3)
        stream=Stream(s,image)
        slot=writer(c)
        stream.block(variable=True)
        ptr=SLOTS+588*slot+576
        assert read(c,ptr,12)==stream.deck_left
        assert read(c,META+slot,1)==bytes([49])
        assert read(c,META+4,1)==bytes([48])
        for i in range(3):
            index=writer(c)
            pending=bool(read(c,META+index,1)[0])
            assert pending==(i==2)
            assert can_accept(c)==(i<2)
            if guard and not can_accept(c):break
            playback_packet(s.pipe,(100+i,200+i)*98)
            print('guard',guard,'additional packet',i+1,'slot',index,'next',writer(c),'tail intact',read(c,ptr,12)==stream.deck_left)
        assert (read(c,ptr,12)==stream.deck_left)==guard
        if guard:
            # First queued packet is processed only after two further arrivals.
            assert call(s,0xcec4,1)==1
            src=call(s,0xcef2,0)
            assert src==SLOTS+588*((slot+1)%3)
            c.mem_write(META+(slot+1)%3,bytes([49]))
            c.mem_write(META+8,bytes([48]))
            c.mem_write(WORK+1624,bytes(400))
            assert call(s,TAIL,WORK,SLOTS,1)==0
            lane=(read(c,WORK+16,768)*2)[576:1152]
            wire=read(c,WORK+WIRE[1],235)
            pcm,ctrl=match(1,lane,wire)
            frame=(100).to_bytes(3,'little')+(200).to_bytes(3,'little')
            assert pcm==stream.deck_left+bytes(4)+(frame*2+bytes(4))*47
            assert not ctrl
            call(s,0xcf08)
            assert can_accept(c)
            print('PASS released only after consuming the tail, 1 previous + 47 new frames match')
        else:
            assert call(s,0xcec4,1)==0
            print('CONTROL native queue reports nonempty',0)
        verify(traffic=False)
        stream.finish()
    print('PASS positive and negative cases. Admission guard simulated only, rejected packet not recovered.')
if __name__=='__main__':check()
