import json,glob
for f in sorted(glob.glob('*/*/*.json')+glob.glob('*/*.json')+glob.glob('*probe.json')):
 d=json.load(open(f))
 s=d.get('dsp',{}); w=s.get('raw_words',[])
 print(f,d['time'][11:19],d['mcu']['program'],d['mcu']['phase'],s.get('generation'),s.get('cycles'),s.get('fx_guard'), w[67:75],s.get('levels_dbfs',{}).get('Master_pre'))
