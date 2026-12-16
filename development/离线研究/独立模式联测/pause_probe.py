"""Drop modeled USB service opportunities while the audio ISR continues at 48 kHz."""
from ring_probe import ROOT,RELEASE_BIN,RELEASE_VSB,read_boot,STAGE_SECTOR,StartupPipe,patch,Session,RECORD_QUEUE,UC_HOOK_CODE
from check_duplex_capture_irq import (STOCK,AUTO_DELAY,duplex_configuration,request,GAIN,RATE_REQUEST,read,STATE,stereo,
    ISR,DMA_BANKS,ssi_words,UC_ARM_REG_R0,word,CAPTURE_WAIT,EP3_CSR,DMA_CHANNEL_ENABLE,USB_SOF,
    USB_TX_DMA,USB_TX_FIFO,DMA_STATUS,pack,unpack)
from unicorn import UC_HOOK_MEM_WRITE

def run_pause(app,spi,boot,limit,miss,adapter=None,*,between=None):
    init=StartupPipe.__init__
    def start(pipe,*args,**kw):
        init(pipe,*args,**kw)
        def before_clear(cpu,pc,size,user):cpu.mem_write(RECORD_QUEUE+3,bytes([limit-1]))
        pipe.cpu.hook_add(UC_HOOK_CODE,before_clear,begin=0x834e,end=0x834e)
    stock=STOCK.read_bytes()[256:]
    stage=spi[STAGE_SECTOR:STAGE_SECTOR+3440]
    with patch.object(StartupPipe,'__init__',start):
        s=Session(stock,app[256:],boot,stage,delay=AUTO_DELAY,external_image=spi,configuration=duplex_configuration(stock))
    if adapter:adapter(s.cpu)
    seed=s.start()
    pipe,cpu=s.pipe,s.cpu
    cpu.mem_write(RATE_REQUEST-1,b'\x01')
    cpu.mem_write(GAIN+2,pack('<hh',8192,8192))
    api,getter=0x01000600,0x01000700
    cpu.mem_write(0x01000054,pack('<I',api))
    cpu.mem_write(api+0x40,pack('<I',getter|1));cpu.mem_write(getter,bytes.fromhex('7047'))
    def mode(c,*_):c.reg_write(UC_ARM_REG_R0,0 if c.reg_read(UC_ARM_REG_R0)==channel else 3)
    cpu.hook_add(UC_HOOK_CODE,mode,begin=getter,end=getter)
    occupancy=[]
    def occ(c,how,a,n,v,data):
        if a<=RECORD_QUEUE+2<a+n:occupancy.append((v>>(8*(RECORD_QUEUE+2-a)))&255)
    cpu.hook_add(UC_HOOK_MEM_WRITE,occ,begin=RECORD_QUEUE,end=RECORD_QUEUE+3)
    expected=bytearray();received=bytearray()
    for ms in range(32):
        if ms==5:s.ack(seed,2);s.ack(seed,3)
        if between:between(s,ms)
        for k in range(12):
            n=ms*12+k
            channel,rx2,rx0,_,_=DMA_BANKS[n%2]
            samples=pack('<16i',*((0x1210000+n*256,-0x2340000-n*256,0x3210000,-0x1200000)*4))
            frame=unpack('<16i',samples)
            waiting=ms<5 or word(cpu,CAPTURE_WAIT)
            for base,idx in ((rx2,0),(rx0,2)):
                cpu.mem_write(STATE+base,ssi_words(frame[i+j]>>8 for i in range(0,16,4) for j in (idx,idx+1)))
            pipe.service(ISR)
            expected.extend(bytes(24) if waiting else stereo(samples))
        if 12<=ms<12+miss:continue
        pipe.registers[EP3_CSR]&=~1
        cpu.mem_write(DMA_CHANNEL_ENABLE,bytes(4));pipe.interrupt(bus_status=USB_SOF)
        assert word(cpu,DMA_CHANNEL_ENABLE)&(1<<28)
        end,dest,ctrl=unpack('<III',read(cpu,USB_TX_DMA,12))
        assert dest==USB_TX_FIFO and ((ctrl>>4)&1023)+1==288
        received.extend(read(cpu,end-287,288))
        cpu.mem_write(DMA_CHANNEL_ENABLE,bytes(4))
        cpu.mem_write(DMA_STATUS,pack('<I',1<<28));pipe.service(0xdd58);cpu.mem_write(DMA_STATUS,bytes(4))
    assert len(received)==288*(32-miss) and any(received)
    # Data continuity only. A skipped USB slot itself cannot be recovered this way.
    first=next((i//6 for i,(x,y) in enumerate(zip(expected,received)) if x!=y),None)
    assert miss or first is None
    if adapter:return max(occupancy),first,bytes(received)
    return (miss,limit,max(occupancy),first)

if __name__=='__main__':
    folder=ROOT/'固件交付/KDP8-R10.3'
    app=(folder/RELEASE_VSB).read_bytes();spi=(folder/RELEASE_BIN).read_bytes()
    boot=read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    print('skipped_sofs capacity peak first_mismatch_frame')
    for miss in range(6):
        for cap in (128,64):
            print(*run_pause(app,spi,boot,cap,miss),flush=True)
