from build import *
with TemporaryDirectory() as tmp:
 b,e=base.compile_runtime(Path(tmp),'beat/runtime.c')
 print(len(b),'budget 2240',e)
