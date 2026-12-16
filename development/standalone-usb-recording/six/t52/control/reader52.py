"""Extend the read-only T5 report decoder. Transport is identical."""
from zipfile import ZipFile
def reader(src,dst):
    with ZipFile(src) as z, ZipFile(dst,'x') as out:
        for q in z.infolist():
            data=z.read(q)
            if q.filename=='__main__.py':
                s=data.decode()
                def edit(a,b):
                    nonlocal s
                    assert s.count(a)==1,a
                    s=s.replace(a,b)
                edit('def decode(w):','''def decode_guard(w):
    # These are the last measured dual block's owners, not live controls.
    if w[68] or w[70] or (w[71]>>16)!=0x5232:return None
    return dict(last_primary=w[71]&255,last_secondary=(w[71]>>8)&255,
                max_cycles=w[72],trips=w[73],last_cycles=w[74])

def decode(w):''')
                edit('return dict(generation=w[1]', 'return dict(fx_guard=decode_guard(w),generation=w[1]')
                edit("        print('双效果状态字段只对应旧版 52→75。新转盘和快捷键串联请看 Master 和回录。')","""        if d['fx_guard'] is not None:
            print('双效果超时保护累计触发次数',d['fx_guard']['trips'])
        else:
            print('本次快照没有双效果保护计数。')""")
                edit("        print('PASS T5 reader self-test, no USB open')","""        w=[0]*89
        assert decode(w)['fx_guard'] is None
        w[71:75]=[0x52320302,50066,1,35000]
        assert decode(w)['fx_guard']==dict(last_primary=2,last_secondary=3,max_cycles=50066,trips=1,last_cycles=35000)
        w[68]=1
        assert decode(w)['fx_guard'] is None and 'FX52' in decode(w)['pcm24']
        w[68]=0
        w[70]=1
        assert decode(w)['fx_guard'] is None
        print('PASS T5.2 reader self-test, no USB open')""")
                data=s.encode()
            out.writestr(q,data)
