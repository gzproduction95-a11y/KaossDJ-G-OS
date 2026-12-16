"""Probe resident native pressure and the real worker state at each transition."""
import audio
from audio import prepare, C, send, pump, select, start, stop, move, engine, execute, STATE
from build60 import base
from waits import fixture, HANDLER, WAIT, LOG, MASK, play
from struct import unpack_from

def cc(k,v):return send(k,v)+pump()
def gate(v):return cc(0x5c,127 if v else 0)
def hold(v):return cc(0x5f,127 if v else 0)
def bind(n):return engine.bind_factory(engine.preset(n))
def fire(src,n):return start(src,n,99,20)+pump()
def run(name,actions,native=1):
    image,put,ctl=prepare()
    jump,image[HANDLER]=fixture(12)
    put(WAIT,jump); image[LOG]=bytes(16)
    ctl+=select(native)+pump()+bind(native)+play(96)
    read=C.readout(((STATE,40),(0xff8031b0,2),(0xe938a4,8),(MASK,4),(LOG+12,4)))
    for op,graph,*_ in actions:
        ctl+=op+(bind(graph) if graph else b'')+play(96)+read
    out=execute(image,ctl+C.halfwords(0x6000,C.HALT),480000000)
    assert len(out)==len(actions)*58,(name,len(out),out[-10:].hex())
    print('case',name)
    for i,(_,_,sel,owner,tail,loads,pressed) in enumerate(actions):
        row=out[i*58:i*58+58]
        actual=(row[5]+1,row[8],row[37],unpack_from('<I',row,24)[0],bool(unpack_from('<H',row,40)[0]))
        print(i,actual,'pad',row[4],'XY',row[6:8].hex(),'hold',row[43],flush=True)
        assert row[14]==row[15]==row[36]==0 and row[28:32]==row[32:36] and row[-8:]==bytes(8),row.hex()
        assert actual==(sel,owner,tail,loads,pressed),(i,actual,(sel,owner,tail,loads,pressed),row.hex())
    print('PASS',name)
def cases():
    run('retap, stale controls, switch to new key, return to XY',[
        (fire(2,58),58,1,3,0,1,1),
        (move(2,31,111)+pump()+stop(2),0,1,0,1,1,0),
        (move(2,2,9)+pump()+stop(2)+cc(12,55)+cc(13,88)+cc(0x6e,91),0,1,0,1,1,0),
        (fire(3,58),0,1,4,0,1,1),
        (stop(3),0,1,0,1,1,0),
        (fire(0,52),52,1,1,0,2,1),
        (stop(0),0,1,0,1,2,0),
        (gate(1),1,1,0,0,3,1),
        (gate(0),0,1,0,0,3,0),
        (gate(1),0,1,0,0,3,1),
        (gate(0),0,1,0,0,3,0)])
    run('browse while ringing, re-open identical program, Hold',[
        (fire(1,52),52,1,2,0,1,1),
        (stop(1),0,1,0,1,1,0),
        (select(58)+select(52),0,52,0,1,1,0),
        (hold(1),0,52,0,1,1,0),
        (gate(1),0,52,0,0,1,1),
        (gate(0),0,52,0,0,1,0),
        (fire(4,58),58,52,5,0,2,1),
        (stop(4),52,52,0,0,3,1),
        (hold(0),0,52,0,0,3,0)])
    run('pressed center takes over, released center does not',[
        (gate(1)+fire(1,46),46,1,2,0,1,1),
        (stop(1),1,1,0,0,2,1),
        (fire(2,15),15,1,3,0,3,1),
        (gate(0)+stop(2),0,1,0,1,3,0),
        (select(42),0,42,0,1,3,0),
        (cc(12,12)+cc(13,112)+gate(1),42,42,0,0,4,1),
        (gate(0),0,42,0,0,4,0)])
    run('coalesced stop, stale up and fresh looper history',[
        (fire(1,58),58,1,2,0,1,1),
        (stop(1)+start(3,1)+stop(3),0,1,0,1,1,0),
        (fire(2,66),66,1,3,0,2,1),
        (stop(8)+stop(2),0,1,0,1,2,0),
        (fire(2,66),66,1,3,0,3,1),
        (stop(2),0,1,0,1,3,0),
        (select(77)+gate(1),77,77,0,0,4,1),
        (gate(0),0,77,0,0,4,0)])
    run('center and multiple remotes reuse matching tail',[
        (gate(1)+gate(0),0,52,0,0,0,0),
        (fire(4,52),0,52,5,0,0,1),
        (stop(4)+fire(2,52),0,52,3,0,0,1),
        (stop(2)+gate(1),0,52,0,0,0,1),
        (gate(0)+select(58)+fire(2,52),52,58,3,0,1,1),
        (stop(2)+gate(1),58,58,0,0,2,1),
        (gate(0),0,58,0,0,2,0)],native=52)
    run('native synth selection cancels ringing, rejects shortcuts',[
        (fire(3,58),58,1,4,0,1,1),
        (stop(3),0,1,0,1,1,0),
        (select(87),87,87,0,0,2,0),
        (fire(2,46),0,87,0,0,2,0),
        (select(1),1,1,0,0,2,0)])
with base.isolated():
    audio.b,audio.c=base.candidate()
    print('target',audio.c.hashes)
    cases()
