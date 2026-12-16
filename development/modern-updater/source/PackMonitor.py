from zipfile import ZipFile,ZIP_DEFLATED
from pathlib import Path
import sys,re
dest=Path(sys.argv[1])
src=Path(__file__).resolve().parent
root=src.parents[1]
with ZipFile(dest / "Monitor.pyz", "w", compression=ZIP_DEFLATED) as archive:
    archive.write(src / "MonitorBridge.py", "__main__.py")
    for module in sorted((src / "monitor").glob("*.py")):
        archive.write(module, module.name)
names=re.findall(r'^\| (\d+) \| (.+?) \|', (root/'效果器分析/原厂程序与模块.md').read_text(),re.M)
names=names[:120]
assert [int(t[0]) for t in names]==list(range(1,121))
(dest/'Programs.txt').write_text('\n'.join(t[1] for t in names))
import shutil
shutil.copyfile(src/'English.json',dest/'English.json')
