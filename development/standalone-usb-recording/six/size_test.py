from build import *
with TemporaryDirectory() as tmp:
 b,e=base.compile_runtime(Path(tmp),'six/runtime.c')
 print('stage',len(b)+1852, 'free',2240-len(b),{k:v for k,v in e.items() if k.startswith('duplex_')})
for name in ['pack','meter','load','pulse','panel','finish']:
 f=Path.cwd()/(name+'.S')
 if f.exists(): print(name,len(assemble(f)))
