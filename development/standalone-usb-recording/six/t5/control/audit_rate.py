from state import *
import state
old=state.image
def rate_g():
    g=old()
    g[GLOBAL][0x88:0x8c]=bytes(4)
    g[0xe80000][0x13888:0x1388c]=bytes(4)
    return g
state.image=rate_g
import sys
check(*map(int,sys.argv[1:]))
