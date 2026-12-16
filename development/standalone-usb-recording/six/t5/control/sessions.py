"""Reopen 4- and 6-channel streams using releases already checked by the Swift importer."""
from verify import target
from t5.storage import regression
from delivery import STAGE,DEST
import os
c=target()[1]
print('hashes',c.hashes)
os.environ['T4_STAGE']=str(STAGE if STAGE.exists() else DEST)
for name in ('final','reopen'):
    with regression.inherited(c) as previous:previous.main(name)
