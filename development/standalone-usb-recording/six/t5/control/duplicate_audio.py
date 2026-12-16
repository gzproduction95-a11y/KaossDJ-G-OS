"""Select a preset without touching XY. Attack the same program twice via
different wheels and release only the second. Compare to a single factory voice."""
import inspect
from joint import *
from t5.panel.dsp.check_controller import stop,xy
from unique import select
src=inspect.getsource(joint)
src=src.replace('def joint(n,m,route,frames,timing=False):','def duplicate(n,frames,timing=False):\n    m=n;route=3')
src=src.replace('assert n!=m and 1<=n<=86 and 1<=m<=86','assert 1<=n<=86')
src=src.replace('ctl+=start(1,n,*a[1])+pump()+start(2,m,*z[1])+pump()+engine.bind_factory(engine.preset(m))',
'''ctl+=select(n)+engine.bind_factory(engine.preset(n))
    ctl+=start(1,n,*a[1])+pump()+start(2,n,*z[1])+pump()
    ctl+=xy(2,3,4)+pump()+stop(2)''')
src=src.replace('for voice in (a,z):','for voice in (a,):')
src=src.replace("print('PASS native UART',n,m,route,frames,", "assert any(final)\n    print('PASS duplicate kept single factory audio',n,frames,")
exec(compile(src,'duplicate_audio','exec'))
if __name__=='__main__':
    print('hashes',target()[1].hashes)
    duplicate(1,512)
    duplicate(34,512)
    duplicate(79,16384,True)
