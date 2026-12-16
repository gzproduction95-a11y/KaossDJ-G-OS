from build54 import *
from t5.storage import qualify
import universal_diagnostic as u
from offline_spi_nor import MX25L1606E_12G_SFDP
from zipfile import ZipFile
def add(d):
    td=d/'维护只读'
    td.mkdir(exist_ok=True)
    f=td/'USb读取器.pyz'
    src=HOME.parents[1]
    with ZipFile(f,'x',compression=8) as z:
        z.write(src/'universal_diagnostic.py','__main__.py')
        for file in ['boot_preflight.py','read_spi_diagnostic.py','sfdp_preflight.py']:z.write(src/file,file)
        z.writestr('offline_spi_nor.py','MX25L1606E_12G_SFDP='+repr(bytes(MX25L1606E_12G_SFDP)))
    import shutil
    shutil.copy2(HOME/'maintenance.command',td/'USb维护只读.command')
def verify(c):
    rp=qualify.replay
    with qualify.profile(qualify.installer(),c.dsp,OLD):
        chip=rp.OfflineSectorNOR(c.dsp,duplex=True)
        from check_spi_diagnostic import model_registers
        fixture=rp.fixture
        def registers(*a,**k):
            pipe,control,poll=fixture(*a,**k)
            model_registers(pipe.cpu)
            return pipe,control,poll
        with patch.object(rp,'fixture',registers):
            control,_=rp.attach(chip,c.vsb,c.dsp,OLD)
        def get(kind,code,value,index,length):
            assert kind==0xc0 and code in (0xa0,0xa1,0xd2,0xd3,0xd6,0xd7)
            return control(kind,code,value,index,length)
        print(u.summary(get)['profile'])
        assert u.read_region(get,'mcu-flash',0x5000,123)==c.vsb[256:379]
        assert u.read_region(get,'spi',0x8b000,123)==c.dsp[0x8b000:0x8b07b]
        assert len(u.read_region(get,'mcu-sram',0x20000000,100))==100
        assert not chip.mutations
        print('PASS maintenance summary and read only MCU, SPI, SRAM')
if __name__=='__main__':
    with isolated():
        b,c=candidate()
        print(c.hashes)
        verify(c)
