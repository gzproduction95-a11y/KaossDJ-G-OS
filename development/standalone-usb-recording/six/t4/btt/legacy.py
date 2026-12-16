"""Replay the old T3.3 synthetic drums using the T4 target DSP and ARM decoder."""
import ast
from pathlib import Path
from math import exp, fmod, sin, pi
from random import Random
from struct import pack,iter_unpack
from unittest.mock import patch
import test_btt as target
from panel import start,setup,feed,release,expected,m
from linked import region
from integrated import build6

def fixture(fn,name):
    p=Path(__file__).resolve().parents[2]/'t33'/fn
    tree=ast.parse(p.read_text())
    node=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name==name)
    env=dict(exp=exp,fmod=fmod,sin=sin,pi=pi,Random=Random,pack=pack)
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(p),'exec'),env)
    return env[name]

def main():
    start(build6)
    dsp=region(m.target)
    drum=fixture('drums_33.py','drum')
    buf=fixture('test_meter_33.py','buf')
    beat=(90,115,128,140)
    frac=(123.42,135.78)*2
    drums=b''.join(pack('<4h',*(drum(t,i) for t in beat)) for i in range(48000))
    kicks=b''.join(pack('<4h',*(s>>16 for s in (x,y,x,y))) for x,_,y,_ in iter_unpack('<4i',buf(*frac[:2],0,4)))
    cases=[]
    for name,tracks,tempi in [('kick+cymbal',drums,beat),('fraction',kicks,frac)]:
        assert len(tracks)==384000
        for src in range(4):
            d,t,k,cmds=setup(src,6 if src>=2 else 4)
            with patch.object(target,'inputs',return_value=tracks):
                echo,(a,b),peak,hint=target.run(dsp,cmds)
            feed(d,echo)
            result=release(d,t,k,b or a)
            ref=tempi[src]
            print(name,src,'target',ref,'3s',a/100,'4s',b/100,'applied',result/100,flush=True)
            cases.append((abs((b or a)-ref*100)<=100,expected(round(ref*100))==result))
    assert all(x and y for x,y in cases),cases
    print('PASS legacy T3.3 kick+cymbal and fractional beats, 8 DSP to panel cases')
if __name__=='__main__':main()
