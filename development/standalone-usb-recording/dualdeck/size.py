from build_duplex import *
with TemporaryDirectory() as tmp:
 b,e=compile_runtime(Path(tmp),'dualdeck/runtime.c')
 print(len(b),'budget 1640',e)
