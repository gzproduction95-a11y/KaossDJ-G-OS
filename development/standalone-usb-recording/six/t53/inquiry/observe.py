from pathlib import Path
from zipfile import ZipFile
import sys,time,json,collections,subprocess
sys.path.insert(0,'read37.pyz')
ns={'__name__':'obs'}
exec(ZipFile('read37.pyz').read('__main__.py'),ns)
def live(sec,tag,silent):
    t=time.monotonic()
    p=subprocess.Popen(['./tones',str(sec),tag+'.txt',str(silent)],stdout=subprocess.PIPE,text=True)
    print(p.stdout.readline().strip(),p.stdout.readline().strip(),flush=True)
    with ns['USBConnection']() as dev,open(tag+'.jsonl','w') as log:
        def get(k):
            assert k in range(len(ns['PAGES']))
            return dev._vendor_in(0xe7,k,0x3400,40,'T5 读取',report_transient=True)
        ns['checked'](get)
        last=None;req=False;start=time.monotonic();n=start
        while p.poll() is None and time.monotonic()-start<sec:
            now=time.monotonic()
            if now>=n:
                state=ns['cpu'](get)
                status=tuple(state[k] for k in ('session','phase','program','source_mask','primed'))
                if last!=status:
                    print(round(now-start,2),status,flush=True)
                    last=status
                log.write(json.dumps([round(now-start,3),state])+'\n');log.flush()
                if status[1]==3 and not req:
                    req=True
                    report=ns['one'](get,7)
                    Path(tag+'-probe.json').write_text(json.dumps(report,indent=2))
                    print(report.get('note'),report.get('dsp',{}).get('fx_guard'),flush=True)
                n=now+.25
            time.sleep(.024)
    print(p.communicate(timeout=4)[0],p.returncode)
if __name__=='__main__':live(int(sys.argv[1]),sys.argv[2],int(sys.argv[3]))
