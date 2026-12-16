from verify import target
from t5.storage import regression
import sys
b,c=target()
print(c.hashes)
regression.verify_fixture(c,b.blocks,b.patches)
regression.run(c,sys.argv[1:] or regression.SUITES)
