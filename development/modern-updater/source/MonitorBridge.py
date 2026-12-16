"""GUI transport. stdout is reserved for JSON events. No firmware programming here."""
import sys, time, os, select, json, hashlib
from pathlib import Path
from struct import unpack_from
import panel54 as core
import maintenance54 as maintenance
from read_spi_diagnostic import USBConnection, save_new

def emit(kind, **data):
    print(json.dumps(dict(kind=kind, **data), ensure_ascii=False, allow_nan=False), flush=True)

def store(out, value, ext='.json'):
    target=core.path(out, ext)
    save_new(target, value if isinstance(value, bytes) else json.dumps(value, indent=2, ensure_ascii=False).encode())
    emit('saved', path=str(target))

def service(control, out, args):
    if args == ['info']:
        report=maintenance.summary(control)
        emit('info', text=json.dumps(report, ensure_ascii=False, indent=2))
        store(out,report)
        return
    if len(args)!=3 or args[0] not in maintenance.LIMITS:
        raise ValueError('未选择可读取的区域')
    space, offset, size=args[0],int(args[1],0),int(args[2],0)
    if space=='mcu-sram' and offset>=maintenance.RAM_BASE:offset-=maintenance.RAM_BASE
    if offset<0 or not 0<size<=maintenance.LIMITS[space]-offset:
        raise ValueError('读取范围超出所选区域')
    buf=bytearray()
    while len(buf)<size:
        buf.extend(maintenance.read_region(control,space,offset+len(buf),min(3840,size-len(buf))))
        emit('progress', done=len(buf),total=size)
    store(out,bytes(buf),'-'+space+'.dat')
    emit('info',text=f'{space}    0x{offset:06X}    {size} 字节\nSHA-256    {hashlib.sha256(buf).hexdigest()}\n\n'+
         '\n'.join(f'{offset+i:06X}    '+buf[i:i+16].hex(' ') for i in range(0,min(96,size),16)))

# Keep the pinned T5.4 decoder for legacy devices. T5.7 inserts the two
# Shift slots before prev[] and extends the list of owners by two.
legacy_panel=core.panel
def decode_panel(page):
    if not page or len(page)!=40 or page[20] not in (0x57,0x58):
        return legacy_panel(page)
    if page[0]>11 or any(v>86 for v in page[4:20]) or not all(page[4:12]):
        raise RuntimeError('未读到兼容面板，请普通开机并确认两步固件均已安装。')
    shifts=['左 Shift','右 Shift']
    return dict(owner=(core.NAMES+shifts)[page[0]],temporary=page[1],xy=list(page[2:4]),
                slots=dict(zip(core.SLOTS+shifts,page[4:20])),
                left=list(page[32:36]),right=list(page[36:40]))
core.panel=decode_panel

class Monitor:
    def __init__(self, request,out):
        self.request=request
        self.out=out
        self.log=None
        self.follow=False
        self.batch=None
        self.last=None
        self.next_poll=0
        self.next_capture=0
        core.checked(self.get)
        header=self.get(19)
        core.panel(header)
        self.end=20 if header[20] in (0x57,0x58) else 18
        self.tag=header[self.end]
        self.direct=self.tag in (0x55,0x56,0x57,0x58)
        self.version={0x55:'T5.5',0x56:'T5.6',0x57:'T5.7',0x58:'T5.8'}.get(self.tag,'T5.4')

    def get(self,k):
        if not (0<=k<35 or (k==35 and self.tag in (0x56,0x57,0x58))):raise ValueError('未知页面')
        v=self.request(k)
        if not v or len(v)!=40:raise RuntimeError('未读到兼容面板，请普通开机并确认两步固件均已安装。')
        return v

    def busy(self,page):
        w=35 if self.end==20 else 31
        return page[0] or page[w] or page[w+4]

    def storage(self,page):
        if self.tag not in (0x56,0x57,0x58):return dict(storage="volatile")
        if page[self.end]!=self.tag:raise RuntimeError("分配模式已变化，请重新连接。")
        s=self.get(35)
        offset=4 if self.end==20 else 0
        result={0:'unsupported',1:'saved',2:'saving',3:'error',4:'occupied',5:'ready'}.get(s[24+offset],'error')
        if s[:4]!=(b'KGZ2' if offset else b'KGZ1'):result='error'
        elif result in ('saved','ready') and page[4:self.end]!=s[4:self.end]:result='saving'
        if result=='saved':
            from zlib import crc32
            if crc32(s[:20+offset])!=unpack_from('<I',s,20+offset)[0]:result='error'
        return dict(storage=result,device_id=hex(unpack_from('<I',s,32+offset)[0]),generation=unpack_from('<H',s,self.end)[0])

    def command(self,msg):
        op=msg.get('op')
        if op=='log':
            if self.log:
                self.log.close()
                emit('saved',path=self.log.name)
                self.log=None
            elif msg.get('on'):
                self.log=core.path(self.out,'.jsonl').open('x',encoding='utf-8')
            emit('log',on=self.log is not None)
        elif op=='set':
            idx,fx=msg['slot'],msg['fx']
            if type(idx)!=int or type(fx)!=int:raise ValueError('无效的插槽或效果')
            if not 0<=idx<self.end-4 or not int(idx<8)<=fx<=86:
                raise ValueError('无效的插槽或效果')
            if not self.direct:
                core.assign(self.get,self.request,idx,fx)
            else:
                page=self.get(19)
                if page[self.end]!=self.tag:raise RuntimeError('分配模式已变化，请重新连接。')
                if self.busy(page):
                    raise RuntimeError('效果正在使用，请松手后再点应用。')
                result=self.request(0xa000 | (idx<<8) | fx)
                if not result or len(result)!=40:
                    raise RuntimeError('未确认应用。请松开触区和按键，查看当前分配。')
                if result[self.end]!=self.tag or result[4+idx]!=fx:
                    raise RuntimeError('回读不一致。请先查看当前分配。')
            current=self.get(19)
            if current[4+idx]!=fx:raise RuntimeError('回读不一致。请先查看当前分配。')
            emit('assigned',slots=list(current[4:self.end]),slot=idx,fx=fx,direct=self.direct,**self.storage(current))
            self.next_poll=0
        elif op=='follow':
            self.follow=bool(msg.get('on'))
            if not self.follow and self.batch and not self.batch['save']:self.batch=None
            self.next_capture=0
            emit('follow',on=self.follow)
        elif op=='snap':
            # Joining an in-flight request avoids interleaving two generations.
            if self.batch:
                self.batch['save']=True
                emit('capture',done=0,total=89)
            else:self.begin(True)
        else:raise ValueError('不支持此操作')

    def begin(self, save):
        self.next_capture=time.monotonic()+4
        phase=unpack_from('<II',self.get(2))
        if not phase[0] or phase[1] not in (3,7):
            if save:
                store(self.out,dict(version=self.version,storage=self.storage(self.get(19)),mcu=core.cpu(self.get),note='音频会话未开启，只有主控数据'))
            emit('waiting',text=('已保存主控。' if save else '')+'要读取 DSP，请在 Live 选 KAOSS DJ 作为输入。')
            return
        initial=core.cpu(self.get)
        if unpack_from('<II',self.get(1))!=phase:raise RuntimeError('音频会话刚刚改变，请稍后再试。')
        self.batch=dict(key=phase,save=save,pages=[],until=time.monotonic()+12,initial=initial,
                        stamp=core.datetime.now().astimezone().isoformat())
        emit('capture',done=0,total=89)

    def fragment(self):
        b=self.batch
        packet=self.get(2)
        if unpack_from('<II',packet)!=b['key'] or time.monotonic()>b['until']:
            self.batch=None
            self.next_capture=time.monotonic()+4
            emit('waiting',text='DSP 会话变化或超时，未使用不完整的快照。')
            return
        part=core.word(packet[16:])
        if not part or (b['pages'] and packet==b['pages'][-1]):return
        b['pages'].append(packet)
        if part[0]%10==0:emit('capture',done=part[0],total=89)
        if part[0]!=88:return
        try:w=core.collect(b['pages'])
        except RuntimeError:return
        token=(b['key'],w[1])
        if token==self.last:return
        d=core.decode(w)
        self.last=token
        self.batch=None
        self.next_capture=time.monotonic()+4
        emit('dsp',levels=d['levels_dbfs'],cycles=d['cycles'],same=d['pre_equals_tx'],
             loads=d['fx']['loads'],generation=d['generation'],owner=d['fx']['owner'],stamp=b['stamp'])
        if b['save']:
            store(self.out,dict(version=self.version,storage=self.storage(self.get(19)),time=b['stamp'],mcu=b['initial'],dsp=d,mcu_end=core.cpu(self.get)))

    def tick(self):
        now=time.monotonic()
        if now>=self.next_poll:
            self.next_poll=now+.1
            page=self.get(19)
            row=core.status(lambda k: page if k==19 else self.get(k))
            row['slots']=list(page[4:self.end])
            row.update(self.storage(page))
            row['direct']=self.direct
            row['assign_idle']=not (self.busy(page))
            if self.log:print(json.dumps(row,ensure_ascii=False),file=self.log,flush=True)
            emit('panel',**row)
        if self.batch:self.fragment()
        elif self.follow and now>=self.next_capture:self.begin(False)

    def loop(self):
        pending=b''
        try:
            while True:
                self.tick()
                if not select.select([sys.stdin],[],[],.003 if self.batch else .05)[0]:continue
                chunk=os.read(sys.stdin.fileno(),4096)
                if not chunk:break
                pending+=chunk
                while b'\n' in pending:
                    data,pending=pending.split(b'\n',1)
                    msg=json.loads(data)
                    if msg['op']=='stop':return
                    try:self.command(msg)
                    except (OSError,RuntimeError,ValueError) as e:emit('refused',text=str(e))
        finally:
            if self.log:self.log.close()

def main():
    if sys.argv[1:]==['selftest']:
        core.selftest()
        return
    mode,out=sys.argv[1],Path(sys.argv[2])
    if mode=='service':
        with maintenance.DiagnosticConnection() as dev:service(dev.control,out,sys.argv[3:])
    elif mode=='monitor':
        with USBConnection() as dev:
            def request(k):return dev._vendor_in(0xe7,k,0x3400,40,'T5.4 USB',report_transient=True)
            Monitor(request,out).loop()
    else:raise ValueError('未知操作')
if __name__=='__main__':
    try:main()
    except Exception as exc:
        emit('failure',text=str(exc))
        sys.exit(1)
