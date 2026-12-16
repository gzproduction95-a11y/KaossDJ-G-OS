"""The last processed XY must control the release, including borrowed-pad moves.
Compare actual stop packets with the native release callback from the same
starting state. Test mixed effects and higher feedback, not just XY center.
"""
from unittest.mock import patch
import audio, waits, tails
from build60 import base

def moved(src,fx,x,y):
    return audio.start(src,fx,64,64)+audio.pump()+audio.move(src,x,y)

with base.isolated(), patch.object(tails,'start',moved):
    audio.b,audio.c=base.candidate()
    print('target',audio.c.hashes)
    waits.L=waits.R=0
    for n,src,x,y in ((13,2,99,82),(15,8,44,88),(53,1,70,91),(58,0,106,116)):
        a=tails.render(n,'letgo',src,x,y)
        b=tails.render(n,'new',src,x,y)
        assert a[:2]==b[:2] and any(b[0]),(n,x,y)
        print('PASS last applied coordinates',n,src,x,y)
    print('PASS mixed presets, feedback and moving controllers match the native release')
