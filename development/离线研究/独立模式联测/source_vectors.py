"""Identifiable unit-test waves presented as PCM bytes, not a device emulator."""
from struct import pack,unpack
from math import sin,pi

def frames(mute=-1):
    pcm=[]
    for i in range(192):
        pcm.extend(0 if ch==mute else round((900+ch*400)*sin((2*pi*(ch+2)*i/173)+.5)) for ch in range(6))
    packet=pack('<1152h',*pcm)
    return [unpack('<6h',packet[n:n+12]) for n in range(0,len(packet),12)]

def pack6(f):
    return [((f[j]&65535)<<8)|(f[4+j//2]>>(8-8*(j%2))&255) for j in range(4)]
