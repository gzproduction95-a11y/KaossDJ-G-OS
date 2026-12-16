import audio, sound
from first import base
with base.isolated():
    audio.b,audio.c=base.candidate()
    print(audio.c.hashes)
    for ref in (True, False):
        print('native-only' if ref else 'after wheel')
        sound.trial(1,52,frames=8192,reference=ref)
