.text
/* P5 = flux base, R0 = selected signed mono sample, once per block.
   Contiguous mirrored ring. Schedule two snapshots, each on immutable prefix.
   Once latched, a result is held until the panel releases or resets. */
stream:
 [--SP]=RETS; [--SP]=P5;
 P4=2880 (X); P4=P4+P5;
 R2=[P4+4]; R3=770 (X); CC=R2==R3; IF CC JUMP maybe_score;
 P0=[P4]; P1=[P4+8]; P0=P0+P1; W[P0++]=R0;
 P2=510 (X); P0=P0+P2; W[P0]=R0;
 R0=P1; R0+=2; R0<<=23; R0>>=23; [P4+8]=R0;
 R1=[P4+12]; R1+=1; [P4+12]=R1;
 R2=256 (X); CC=R1<R2; IF CC JUMP leave;
 R1=[P5]; CC=R1==0; IF !CC JUMP dispatch;
 P0=[P4]; P1=R0; P0=P0+P1; [P5+4]=P0;
dispatch:
 CALL flux;
 P4=2880 (X); P4=P4+P5;
 R1=[P5]; CC=R1==0; IF !CC JUMP maybe_score;
 R0=[P5+28]; R1=[P5+32];
 R2=R0<<1; R0=R0+R2; R0=R0+R1; R0>>=3;
 R1=2047 (X); R0=MIN(R0,R1);
 R2=[P4+4]; CC=R2==0; IF !CC JUMP keepflux;
 R0=0;
keepflux:
 P0=[P4+16]; W[P0++]=R0; [P4+16]=P0;
 R2+=1; [P4+4]=R2;
 R3=570 (X); CC=R2==R3; IF CC JUMP begin_score;
 R3=770 (X); CC=R2==R3; IF !CC JUMP maybe_score;
begin_score:
 P0=[P4+20]; [P0+4]=R2; R1=0; [P0+20]=R1;
 R1=1; [P4+24]=R1;
maybe_score:
 R1=[P4+24]; CC=R1==0; IF CC JUMP leave;
 [--SP]=P4; P5=[P4+20]; CALL score; P4=[SP++];
 R1=[P5+20]; R2=861 (X); CC=R1==R2; IF !CC JUMP leave;
 R1=0; [P4+24]=R1; R0=[P5+40];
 CC=R0==0; IF CC JUMP leave;
 [P4+28]=R0;
leave:
 P5=[SP++]; RETS=[SP++]; RTS;
