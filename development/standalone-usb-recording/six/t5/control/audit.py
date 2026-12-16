from shadow import *
def trace(n=52):
 g=image()
 step=0
 def dot():
    nonlocal step
    step+=1
    return C.constant(0,step)+C.halfwords(0xf880)
 c=C.constant(14,C.STACK-128)
 for addr in [0xad517c,0xadebda,0xffa09db0,new(0xad517c),new(0xadebda)]:
    c+=C.call(addr,12000 if addr==0xffa09db0 else None)+dot()
 c+=prepare(n,106,116)+dot()+C.halfwords(0x6000,C.HALT)
 print(run(g,c,18000000))
if __name__=='__main__':trace()
