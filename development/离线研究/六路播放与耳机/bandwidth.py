"""Full-speed budget for three isochronous endpoints using Linux usb_calc_bus_time."""
from pathlib import Path
import sys
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'standalone-usb-recording'))
from capture_profile import descriptors,CONFIG_ADDRESS,APP_ADDRESS,duplex_configuration

def usec(n,receiving):
    bits=n*8*7//6
    return ((7268 if receiving else 6265)+1000+8354*(31+10*bits)//1000)/1000

def report(name,play,cap,fb):
    us=usec(play,False)+usec(cap,True)+usec(fb,True)
    print(f'{name:24s} {play}+{cap}+{fb} bytes, {us:.1f} us / 900')
    return us
def audio(data,alt):
    endpoints={}
    for d in descriptors(data):
        if d[1]==4: iface,setting=d[2:4]
        if d[1]==5 and iface in (1,2) and setting==alt:
            assert d[6]==1
            endpoints[d[2]]=int.from_bytes(d[4:6],'little')
    return tuple(endpoints[i] for i in (1,131,129))
if __name__=='__main__':
    f=(root/'official/KaossDJ_v0106.vsb').read_bytes()[256:]
    start=CONFIG_ADDRESS-APP_ADDRESS
    d=f[start:start+int.from_bytes(f[start+2:start+4],'little')]
    for a in (1,2): report('stock alternate '+str(a),*audio(d,a))
    dual=duplex_configuration(f)
    vsb=next((root/'固件交付/KDP8-R10.3').glob('*.vsb')).read_bytes()
    spi=(root/'固件交付/KDP8-R10.3/KDP8_R10.3_DSP.bin').read_bytes()
    assert dual in vsb or dual in spi[0x80000:0x81000]
    assert audio(dual,1)==(294,294,3)
    report('R10.3',*audio(dual,1))
    for n,b,c in [(4,24,24),(6,24,24),(6,16,24),(6,24,16)]:
        report(f'{n}x{b} playback 2x{c} IN',49*n*(b//8),49*2*(c//8),3)
    assert report('6x24+2x24 even at 48',864,288,3)>900
