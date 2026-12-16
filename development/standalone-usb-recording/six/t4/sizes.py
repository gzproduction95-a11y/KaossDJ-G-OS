from candidate import *
import sys
for f in sys.argv[1:] or ['ui','monitor']:
 try:
    code=assemble(Path.cwd()/(f+'.S'))
    print(f,len(code),code.hex())
 except Exception as exc:print(exc)
