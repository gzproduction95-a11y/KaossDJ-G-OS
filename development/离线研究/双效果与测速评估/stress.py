"""Put the final scoring ticks over the simultaneous T3.3 startup and audio load."""
from trial import run
off=run((52,52),blocks=168,check=True)
for start in (35268,35214,47268,47214):
 result=run((52,52),blocks=168,btt=start)
 assert result[0]==off[0] and result[2]==(8998 if start<36000 else 9001)
 print('PASS held 52+52',start,'identical blocks',len(result[0]),flush=True)
