from pathlib import Path
import json
f=Path(__file__).resolve().parent
rows=[q.split('|')[1:-1] for q in (f.parent/'原厂程序与模块.md').read_text().split('## 按模块')[0].splitlines() if q.startswith('| ') and q.split('|')[1].strip().isdigit()]
assert len(rows)==120 and [int(q[0]) for q in rows]==list(range(1,121))
names=['空槽']+[r[1].strip() for r in rows]
layout=[r for r in rows if all(x.strip()=='—' for x in r[4:7])]
print('First two slots only',len(layout))
print('Five populated slots',sum(all(x.strip()!='—' for x in r[2:7]) for r in rows))
defaults=[52,34,14,1,75,42,63,48]
assert set(defaults)<=set(int(r[0]) for r in layout)
assert '</' not in json.dumps(names)
s=(f/'layout.in').read_text().replace('__PROGRAMS__',json.dumps(names,ensure_ascii=False)).replace('__PRESETS__',json.dumps(defaults)).replace('__LOGIC__',(f/'gestures.js').read_text())
(f/'双效果面板.html').write_text(s)
