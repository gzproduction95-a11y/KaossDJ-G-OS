"""Fixture for reconnecting a known recording session and absolute FX controls.
No hardware access. The reverse request is supplied by the test harness.
"""
from struct import pack,unpack_from
from stream_join import Join,MASK
from aux_wire import send
from check_join import ssi
from check_dsp_master_block_gate import session_frame,SESSION_VERSION

def snapshot(token,a,b):
    return [bytes(t) for t in session_frame(token,8192,65)]+[bytes([0xb7,0x57,a]),bytes([0xb8,0x57,b])]

def valid(parts):
    if len(parts)!=13:return False
    if parts[0]!=b'\xb6\x72\x4d':return False
    checksum=SESSION_VERSION
    for msg in parts[1:10]:
        if msg[:2]!=b'\xb6\x73' or msg[2]>127:return False
        checksum=((checksum<<1|checksum>>6)&127)^msg[2]
    if parts[5][2]>15 or parts[8][2]>3:return False
    if parts[10]!=bytes([0xb6,0x74,checksum]):return False
    return all(msg[:2]==bytes([key,0x57]) and msg[2] in (0,127)
               for msg,key in zip(parts[11:],(0xb7,0xb8)))

class Refresh:
    def __init__(self):
        self.parts=[]
        self.epoch=None
        self.commits=[]
    def __call__(self,j,seq,ctrl):
        if self.epoch!=j.epoch:
            self.parts=[]
            self.epoch=j.epoch
        # Reserved test records. Ordinary commands are complete status triplets.
        if len(ctrl)!=8 or not 0x40<=ctrl[0]<=0x4c:
            self.parts=[]
            return ctrl if len(ctrl)==3 and ctrl[0] in (0xb6,0xb7,0xb8) else b''
        part=ctrl[0]-0x40
        token=unpack_from('<I',ctrl,1)[0]
        if j.synced or token!=j.epoch:
            self.parts=[]
            return b''
        if part==0:self.parts=[]
        if part!=len(self.parts):
            self.parts=[]
            return b''
        self.parts.append(ctrl[5:])
        if len(self.parts)==13:
            if valid(self.parts) and j.confirm_state(token):
                self.commits.append((token,seq,self.parts))
            self.parts=[]
        return b''

def check():
    initial=snapshot(3,127,0)
    newest=snapshot(4,0,127)
    for kind in ('drop','flip','reorder','duplicate','old_epoch'):
        for index in range(13):
            rx=Refresh()
            j=Join(control=rx)
            n=MASK-5
            def step(ctrl,mode=None):
                nonlocal n
                lane,wire=send(n,bytes(768),ctrl)
                if mode!='drop':j.uart(wire)
                ssi(j,lane)
                n=(n+1)&MASK
            def refresh(state,epoch,fault=None):
                for k,msg in enumerate(state):
                    bad=fault if k==index else None
                    part=(k+1)%13 if bad=='reorder' else k
                    if bad=='flip':msg=msg[:2]+bytes([msg[2]^0x80])
                    token=epoch-1 if bad=='old_epoch' else epoch
                    ctrl=bytes([0x40+part])+pack('<I',token)+msg
                    step(ctrl,bad)
                    if bad=='duplicate':step(ctrl)
            step(b'');step(b'')
            assert j.lock and not j.synced
            refresh(initial,j.epoch)
            assert j.synced and [x[2] for x in rx.commits]==[initial]
            step(b'\xb6\x75\x4d')
            assert j.out[-1][2]==b'\xb6\x75\x4d'
            stale=j.epoch
            step(b'','drop')
            step(b'');step(b'')
            assert j.lock and not j.synced
            refresh(initial,stale)
            assert len(rx.commits)==1
            refresh(newest,j.epoch,kind)
            # Repeated first restarts reassembly. A repeated last is already committed.
            complete=kind=='duplicate' and index in (0,12)
            assert j.synced==complete,(kind,index)
            if not complete:
                assert len(rx.commits)==1
                step(b'');step(b'')
                assert j.lock and not j.synced
                refresh(newest,j.epoch)
            assert [x[2] for x in rx.commits]==[initial,newest]
            assert [ctrl for _,_,ctrl in j.out if ctrl]==[b'\xb6\x75\x4d']
            step(b'\xb7\x57\x00')
            assert j.synced and j.out[-1][2]==b'\xb7\x57\x00'
    print('PASS 65 refresh disruptions, 33-byte session + two FX triplets, 13 blocks per complete snapshot')
    print('MODEL only: request epoch provided by harness, commit logged, no MCU reply or DSP state write')
if __name__=='__main__':check()
