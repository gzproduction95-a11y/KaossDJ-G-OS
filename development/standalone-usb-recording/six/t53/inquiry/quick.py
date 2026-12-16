import struct,json,glob,collections,math
rows=[json.loads(x) for x in open("test1.jsonl")]
print(len(rows))
def pk(h):
 b=bytes.fromhex(h)
 return max(abs(int.from_bytes(b[i:i+3],'little',signed=True)) for i in range(0,len(b),3))
for i in range(0,len(rows),16):
 group=rows[i:i+16]
 print(round(group[0][0]),set(d['phase'] for _,d in group),set(d['program'] for _,d in group),round(20*math.log10(max(pk(h) for _,d in group for h in d['usb_record_head'])/2**23)),len(set(d['pages']['0xe70'] for _,d in group)))
print(collections.Counter(d['pages']['0xe70'][:36] for _,d in rows).most_common(7))
