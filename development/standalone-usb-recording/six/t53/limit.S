/* Both FX only. Decay a shared peak reference from the first voice,
   then cap the second to this envelope. Do not raise quiet signals. */
limited:
R2=[SP+12]; R2=ABS R2;
R1=[SP+16]; R1=ABS R1;
R2=MAX(R1,R2);
[--SP]=(R7:4);
P1.L=0x9400; P1.H=0xcc;
R3=[P1]; R4=R3>>>12; R3=R3-R4;
R2=MAX(R2,R3);
R4.L=0; R4.H=128;
R2=MAX(R2,R4); [P1]=R2;
R2=R2>>>1;
P0.L=0x0918; P0.H=0xff80;
R0=[P0]; R1=[P0+4];
R3=ABS R0; R7=ABS R1; R7=MAX(R7,R3);
R7=R7>>16; R7+=1;
R3=32767 (Z);
R6=R3.L*R7.L (FU);
CC=R6<=R2 (IU); IF CC JUMP recovery;
/* Conservative Q15 ratio, no floating point or divider. */
R3=0; R4=16384 (Z); P2=15;
LSETUP(iter,halve) LC0=P2;
iter: R5=R3+R4;
R6=R5.L*R7.L (FU);
CC=R6<=R2 (IU);
IF CC R3=R5;
halve: R4=R4>>>1;
recovery:
R7=32767 (Z);
R4=[P1+4]; R5=R4>>>11; R4=R4-R5; R4+=-1;
R5=R7-R3; R4=MAX(R4,R5); [P1+4]=R4;
CC=R4==0; IF CC JUMP unity;
R3=R7-R4;
R4=R3.L*R0.H (IS); R5=R3.L*R0.L (FU);
R4=R4<<1; R5=R5>>15; R0=R4+R5;
R4=R3.L*R1.H (IS); R5=R3.L*R1.L (FU);
R4=R4<<1; R5=R5>>15; R1=R4+R5;
[P0]=R0; [P0+4]=R1;
unity:
(R7:4)=[SP++];
JUMP done;
