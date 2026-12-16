"""Check that timing tests read separate paths and can detect a delay."""
import measure as m

def run():
    for v,deck,transport in [('1.06','A','rca'),('T4','B','usb4'),('T5','A','usb6'),('T5','B','rca_rec')]:
        image=m.raw_for(v)
        def fixture(monitor='cue',route='idle52',**kw):
            return m.simulate(image,deck,transport,route,monitor,**kw)
        base=fixture()
        static=fixture(phases=None)
        assert static==base
        off=fixture('off')
        assert not any(a or b for a,b in off['phones'][400:]) and off['main']==base['main']
        muted=fixture(master=0)
        assert not any(a or b for a,b in muted['main'][400:]) and muted['phones']==base['phones']
        triggered=fixture(route='hold52')
        assert triggered['main']!=base['main'] and triggered['phones']==base['phones']
        print('PASS',v,deck,transport,'fixed vs rotating DMA, cue off, master muted, touch #52')
    ref=[(a*65536,b*65536) for a,b in m.MARK]
    for i in (0,1,4,28,97):
        v=[m.ZERO]*i+ref
        for data in m.compare(ref,v):
            assert data['offset_from_main']==i
    print('PASS timing control offsets',0,1,4,28,97)

if __name__=='__main__':run()
