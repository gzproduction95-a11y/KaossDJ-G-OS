"""Exercise packed FFT on full-scale, non-musical, stereo-selected PCM boundaries."""
from verify import *
import random,math,subprocess
def main():
 rng=random.Random(23410)
 code=harness(160)
 cases=[
  ('dc-min',lambda i:-32768),('dc-max',lambda i:32767),
  ('square',lambda i:32767 if (i//21)%2 else -32768),
  ('nyquist',lambda i:32767 if i%2 else -32768),
  ('noise',lambda i:rng.randrange(-32768,32768)),
  ('clip',lambda i:rng.choice((-32768,32767))),
  ('sweep',lambda i:round(32767*math.sin(i*i/8100))),
  ('quiet',lambda i:rng.randrange(-11,12))]
 for name,fun in cases:
  x=struct.pack('<48000h',*(fun(i) for i in range(48000)))
  want=subprocess.check_output(['build/feature'],input=x)[:160*8]
  actual=run(code,[(0x40000,context()),(0x50000,x)],160*8)
  assert actual==want,(name,next(i for i,(a,b) in enumerate(zip(actual,want)) if a!=b))
  print(name,160,'frames bit-exact',flush=True)
if __name__=='__main__':main()
