# Run a single, timed duplex session. Never overlap USB readers.
import subprocess,time,sys,pathlib
tag=sys.argv[1]
reader=pathlib.Path(sys.argv[2])
def snap(i):
    try:
        r=subprocess.run(['/usr/bin/python3','-IB',str(reader),'--output',str(pathlib.Path(tag)/str(i))],capture_output=True,timeout=17,text=True)
        print(time.monotonic()-now,i,r.returncode,r.stdout.splitlines()[-3:],r.stderr[-100:],flush=True)
    except subprocess.TimeoutExpired:print(i,'timeout',flush=True)
p=subprocess.Popen(['./tones','115',tag+'.txt','0'],stdout=subprocess.PIPE,text=True)
try:
    print(p.stdout.readline().strip(),p.stdout.readline().strip(),flush=True)
    now=time.monotonic()
    for i,t in enumerate([2,47,83,102]):
        while p.poll() is None and time.monotonic()<now+t and not pathlib.Path(tag+'.stop').exists():time.sleep(.25)
        if p.poll() is not None or pathlib.Path(tag+'.stop').exists():break
        snap(i)
    if p.poll() is None and not pathlib.Path(tag+'.stop').exists():p.wait(timeout=19)
finally:
    if p.poll() is None:p.terminate()
    try:print(p.communicate(timeout=4),p.returncode)
    except subprocess.TimeoutExpired:
        p.kill();p.wait()
