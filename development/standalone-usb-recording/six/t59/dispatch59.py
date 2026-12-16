"""Standalone Blackfin audio dispatch used from 2.0.2 through 2.0.4."""


def dispatch_source(isr, history):
    # Factory program changes post a mask at 0xff801f10 and sleep until
    # the audio thread retires it (e.g. ADD582..ADD592). LOADING must
    # only select what we hear. Never use it to suspend native DSP work.
    return f""".text
LINK 12;
{isr.load('P1',isr.MIX)}
CALL(P1);
{isr.load('P0',0xcc910e)}
R2=B[P0] (Z);
CC=R2==0; IF !CC JUMP dry;
{isr.load('P0',0xcc9124)}
R2=B[P0] (Z);
CC=R2==0; IF CC JUMP history_record;
R2+=-1; B[P0]=R2;
CC=R2==0; IF CC JUMP history_record;
R3=R2; R2=64; R2=R2-R3;
{isr.load('P1',isr.DATA+0x908)}
{isr.load('P2',isr.DATA+0x918)}
/* Linear dry-to-wet crossfade. Multiply separately before adding,
   so opposite-polarity full-scale samples cannot overflow. */
R0=[P2]; R1=[P1]; R1>>>=6; R0>>>=6;
R0*=R2; R1*=R3; R0=R0+R1; [P2]=R0;
R0=[P2+4]; R1=[P1+4]; R1>>>=6; R0>>>=6;
R0*=R2; R1*=R3; R0=R0+R1; [P2+4]=R0;
JUMP history_record;
dry:
{isr.copy_stereo(isr.DATA+0x908,isr.DATA+0x918)}
history_record:
{isr.load('P0',isr.DATA+0x918)}
R0=[P0]; R1=[P0+4];
R2=PACK(R1.H,R0.H);
{isr.load('P1',history.HEAD)}
R0=[P1]; P2=R0;
{isr.load('P0',history.RING)}
P0=P0+(P2 << 2);
[P0]=R2;
R0+=1; R0=R0.L (Z); [P1]=R0;
R1=[P1+4]; R2={history.COUNT} (Z);
R1+=1; R1=MIN(R1,R2); [P1+4]=R1;
UNLINK; RTS;
.balign 4
"""
