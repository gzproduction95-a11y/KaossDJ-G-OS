from t5.panel import link
from pathlib import Path
link.HERE=Path(__file__).resolve().parent
p,e=link.compile_panel(0x20004a51,0x200049bc)
print(len(p),'available',0x49bc-0x4370,e)
