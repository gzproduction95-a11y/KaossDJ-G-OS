/* 2.0.4 UART decode and foreground FX control. Only the foreground job
   changes the graph. R0/R1 at uart are the stock object and MIDI packet. */
.text
JUMP.L uart;
JUMP.L worker;
JUMP.L stock_load_gate;

.macro ADDR reg, value
    \reg\().L = \value & 0xffff;
    \reg\().H = (\value >> 16) & 0xffff;
.endm
.macro INVOKE value
    ADDR P1, \value
    CALL (P1);
.endm

/* STATE words/bytes. Active source ids are one-based. 0 means absent.
   NATIVE bits: physical pad, HOLD, latched effect. Owner 1 is the Shift
   shortcut protocol id. PRIMARY=0 with TAIL=1 means the shortcut has
   released, but its single factory graph still owns the delay lines. */
.equ RX_HEADER, 0
.equ RX_PHASE, 1
.equ RX_X, 2
.equ RX_Y, 3
.equ NATIVE, 4
.equ NATIVE_PROGRAM, 5
.equ NATIVE_X, 6
.equ NATIVE_Y, 7
.equ PRIMARY, 8
.equ NATIVE_DEPTH, 11
.equ PRIMARY_PROGRAM, 12
.equ NATIVE_DEPTH_KNOWN, 13
.equ LOADING, 14
.equ WAKE, 15
.equ GENERATION, 16
.equ TAIL, 37
.equ PAD_USED, 38
.equ INPUT_FX, 86

uart:
    LINK 12;
    [--SP] = (R7:4,P5:3);
    SP += -12;
    R7 = R0;
    R6 = R1;
    P0 = R1;
    R4 = B[P0+8] (Z);
    R5 = B[P0+9] (Z);
    R2 = B[P0+10] (Z);
    ADDR P5, STATE
    R1 = 0xc6 (X);
    CC = R4 == R1;
    IF CC JUMP program;
    R1 = 0xb6 (X);
    CC = R4 == R1;
    IF !CC JUMP pass_ordinary;
    R1 = 0x78 (X);
    CC = R5 == R1;
    IF CC JUMP header;
    R1 = B[P5+RX_PHASE] (Z);
    CC = R1 == 0;
    IF CC JUMP native_control;
    /* Exact X, Y, program order. Never feed accepted frame fields
       into the stock CC table. Another 78 header always resynchronizes. */
    R1 += 0xb;
    CC = R5 == R1;
    IF !CC JUMP invalid_field;
    R1 = 127 (X);
    CC = R1 < R2 (IU);
    IF CC JUMP invalid_field;
    R3 = 0xc (X);
    CC = R5 == R3;
    IF CC JUMP store_x;
    R3 = 0xd (X);
    CC = R5 == R3;
    IF CC JUMP store_y;
    R1 = INPUT_FX (X);
    CC = R2 < R1 (IU);
    IF !CC JUMP invalid_field;
    R3 = B[P5+RX_Y] (Z);
    JUMP completed;

program:
    R1 = 0;
    B[P5+RX_PHASE] = R1;
    R1 = 120 (X);
    CC = R5 < R1 (IU);
    IF !CC JUMP pass_ordinary;
    B[P5+NATIVE_PROGRAM] = R5;
    R0=0; B[P5+PAD_USED]=R0;
    R1 = INPUT_FX (X);
    CC = R5 < R1 (IU);
    IF CC JUMP pass_ordinary;
    R0=0; [P5+32]=R0;
    CALL request_service;
    JUMP pass_ordinary;

header:
    R0 = 0;
    B[P5+RX_PHASE] = R0;
    CC = R2 == 0;
    IF CC JUMP pass_ordinary;
    R1 = 9 (X);
    CC = R2 <= R1 (IU);
    IF CC JUMP open_frame;
    R1 = 0x11 (X);
    CC = R2 < R1 (IU);
    IF CC JUMP pass_ordinary;
    R1 = 0x19 (X);
    CC = R2 <= R1 (IU);
    IF CC JUMP send_stop;
    R1 = 0x21 (X);
    CC = R2 < R1 (IU);
    IF CC JUMP pass_ordinary;
    R1 = 0x29 (X);
    CC = R2 <= R1 (IU);
    IF CC JUMP open_frame;
    JUMP pass_ordinary;
send_stop:
    R1 = R2;
    JUMP schedule;
open_frame:
    B[P5+RX_HEADER] = R2;
    R0 = 1;
    B[P5+RX_PHASE] = R0;
    JUMP consumed;

store_x:
    B[P5+RX_X] = R2;
    R1 = 2;
    B[P5+RX_PHASE] = R1;
    JUMP consumed;

store_y:
    R1 = B[P5+RX_HEADER] (Z);
    R0 = 0x21 (X);
    CC = R1 < R0 (IU);
    IF !CC JUMP finish_xy;
    B[P5+RX_Y] = R2;
    R1 = 3;
    B[P5+RX_PHASE] = R1;
    JUMP consumed;
finish_xy:
    R3 = R2;
    R2 = 0;
completed:
    R0 = 0;
    B[P5+RX_PHASE] = R0;
    R1 = B[P5+RX_HEADER] (Z);
    R0 = B[P5+RX_X] (Z);
    R0 <<= 8;
    R3 <<= 16;
    R2 <<= 24;
    R1 = R1 | R0;
    R1 = R1 | R3;
    R1 = R1 | R2;
schedule:
    /* The single desired owner, X, Y and program fit an aligned word.
       Only the foreground touches the factory effect loader. */
    R4=R1.B (Z);
    R0=[P5+32]; R2=R0.B (Z);
    R3=0x21 (X); CC=R4<R3 (IU); IF CC JUMP not_move;
    R4+=-32; CC=R4==R2; IF !CC JUMP consumed;
    R0>>=24; R0<<=24;
    R1>>=8; R1<<=8;
    R1=R1|R0; R1=R1|R4;
    JUMP store;
not_move:
    R3=0x11 (X); CC=R4<R3 (IU); IF CC JUMP start;
    R4+=-16; CC=R4==R2; IF !CC JUMP consumed;
    R1=0; JUMP record;
start:
    R0=B[P5+NATIVE_PROGRAM] (Z);
    R2=INPUT_FX (X); CC=R0<R2 (IU); IF !CC JUMP consumed;
record:
    R0=[P5+16]; R0+=1; [P5+16]=R0;
store:
    [P5+32]=R1;
    CALL request_service;
    JUMP consumed;
request_service:
    SSYNC;
    R0 = B[P5+WAKE] (Z);
    CC = R0 == 0;
    IF !CC JUMP return_wake;
    LINK 12;
    R0 = 1;
    B[P5+WAKE] = R0;
    SSYNC;
    R0 = 0x4f (X);
    R1 = 0;
    INVOKE 0xb02394
    UNLINK;
return_wake:
    RTS;

invalid_field:
    R0 = 0;
    B[P5+RX_PHASE] = R0;
    R3 = 0xc (X);
    CC = R5 == R3;
    IF CC JUMP consumed;
    R3 += 1;
    CC = R5 == R3;
    IF CC JUMP consumed;
    R3 += 1;
    CC = R5 == R3;
    IF CC JUMP consumed;

native_control:
    R3 = 0xc (X);
    CC = R5 == R3;
    IF CC JUMP save_x;
    R3 += 1;
    CC = R5 == R3;
    IF CC JUMP save_y;
    R1 = 0x6e (X);
    CC = R5 == R1;
    IF CC JUMP save_depth;
    R1 = 0x5c (X);
    CC = R5 == R1;
    IF CC JUMP native_touch;
    R1 = 0x5f (X);
    CC = R5 == R1;
    IF CC JUMP native_hold;
    JUMP pass_ordinary;

save_x:
    B[P5+NATIVE_X] = R2;
    R0 = 0; JUMP pad_cc;
save_y:
    B[P5+NATIVE_Y] = R2;
    R0 = 0; JUMP pad_cc;
save_depth:
    B[P5+NATIVE_DEPTH] = R2;
    R3 = 1;
    B[P5+NATIVE_DEPTH_KNOWN] = R3;
    R0=B[P5+PRIMARY] (Z); R1=B[P5+TAIL] (Z);
    R0=R0|R1; CC=R0==0; IF CC JUMP pass_ordinary;
    JUMP consumed;

native_touch:
    R0 = B[P5+NATIVE] (Z);
    R1 = 64 (X);
    CC = R2 < R1 (IU);
    IF CC JUMP native_touch_up;
    BITSET(R0,0);
    BITSET(R0,2);
    /* Reuse a native effect on the next matching shortcut only after
       a real pad touch and no intervening program change. A zero-filled
       startup record is not proof that preset 01 has finished loading. */
    R1=B[P5+PRIMARY] (Z); R3=B[P5+TAIL] (Z);
    R1=R1|R3; CC=R1==0; IF !CC JUMP save_native;
    R1=1; B[P5+PAD_USED]=R1;
    JUMP save_native;
native_touch_up:
    BITCLR(R0,0);
    CC = BITTST(R0,1);
    IF CC JUMP save_native;
    BITCLR(R0,2);
    JUMP save_native;
native_hold:
    R0 = B[P5+NATIVE] (Z);
    R1 = 64 (X);
    CC = R2 < R1 (IU);
    IF CC JUMP native_hold_off;
    BITSET(R0,1);
    JUMP save_native;
native_hold_off:
    BITCLR(R0,1);
    CC = BITTST(R0,0);
    IF CC JUMP save_native;
    BITCLR(R0,2);
save_native:
    B[P5+NATIVE] = R0;
pad_cc:
    /* Ordinary operation stays on the native decoder. While temporarily
       owning the graph, preserve the raw input bytes that decoder would
       store at E9DB96..E9DBB4, without queuing an early audio event.
       The next single-axis message reads the OTHER axis and the gate
       from that table. A stale zero gate would end the first touch.
       Only unframed B6 0C/0D/5C/5F reach this point. */
    R1=B[P5+PRIMARY] (Z); R3=B[P5+TAIL] (Z);
    R1=R1|R3; CC=R1==0; IF CC JUMP pass_ordinary;
    R1=127 (X); CC=R1<R2 (IU); IF CC JUMP consumed;
    ADDR P0, 0xff803c14
    P1=R5; P0=P0+P1;
    B[P0]=R2;
    SSYNC;
    /* Position never claims a ringing graph. For gate/Hold, R0 is
       the actual touch and latch state, independent of the raw CC. */
    CC=R3==0; IF CC JUMP consumed;
    CC=BITTST(R0,2); IF !CC JUMP consumed;
    CALL request_service;
    JUMP consumed;
pass_ordinary:
    R0 = R7;
    R1 = R6;
    SP += 12;
    (R7:4,P5:3) = [SP++];
    UNLINK;
    LINK 0;
    ADDR P1, 0xe9df06
    JUMP (P1);
consumed:
    SP += 12;
    (R7:4,P5:3) = [SP++];
    UNLINK;
    RTS;

worker:
    P0 = R0;
    R1 = B[P0+4] (Z);
    R2 = 0x4f (X);
    CC = R1 == R2;
    IF CC JUMP service_mailbox;
    LINK 16;
    CALL stock_worker;
    [SP+12] = R0;
    CALL service_mailbox;
    R0 = [SP+12];
    UNLINK;
    RTS;
stock_worker:
    /* Exact stock instructions displaced by the 12-byte far branch. */
    LINK 0x20;
    [SP+0x1c] = P5;
    P5 = R0;
    R1 = 0x50 (X);
    ADDR P1, 0xffa0afa6
    JUMP (P1);

service_mailbox:
    ADDR P0, STATE
    R0 = B[P0+WAKE] (Z);
    CC = R0 == 0;
    IF CC JUMP no_work;
    LINK 12;
    [--SP] = (R7:4,P5:3);
    SP += -12;
    ADDR P5, STATE
    R0=0; B[P5+WAKE]=R0; SSYNC;
    R7=[P5+32]; R4=R7.B (Z);
    R6=B[P5+PRIMARY] (Z);
    CC=R4==0; IF CC JUMP restore;
    B[P5+PRIMARY]=R4;
    R3=B[P5+TAIL] (Z);
    R2=0; B[P5+TAIL]=R2;
    R1=B[P5+PAD_USED] (Z); B[P5+PAD_USED]=R2;
    CC=R1==0; IF CC JUMP check_resident;
    R1=B[P5+NATIVE] (Z);
    CC=BITTST(R1,2); IF CC JUMP check_resident;
    R1=B[P5+NATIVE_PROGRAM] (Z);
    B[P5+PRIMARY_PROGRAM]=R1;
    R3=1;
check_resident:
    R0=R7>>24; R1=B[P5+PRIMARY_PROGRAM] (Z);
    CC=R0==R1; IF !CC JUMP load;
    CC=R6==0; IF CC JUMP retrigger;
    CALL primary_position;
    JUMP commit;
retrigger:
    CC=R3==0; IF CC JUMP load;
    /* A fresh Looper trigger keeps 2.0.2's initialization and history.
       Re-open delay/reverb without clearing their state. */
    R2=65 (X); CC=R0<R2 (IU); IF CC JUMP engage;
load:
    B[P5+PRIMARY_PROGRAM]=R0;
    CALL load_one;
    R0=R7>>24;
    CALL prime_primary;
engage:
    R0=0;
    INVOKE 0xadca28
    CALL primary_position;
    R0=127 (X);
    INVOKE 0xade4aa
    JUMP commit;
restore:
    R3=B[P5+TAIL] (Z);
    R2=R3|R6;
    CC=R2==0; IF CC JUMP commit;
    /* A held pad, latched Hold or native synth wins immediately. */
    R2=B[P5+NATIVE] (Z);
    CC=BITTST(R2,2); IF CC JUMP take_native;
    R0=B[P5+NATIVE_PROGRAM] (Z);
    R1=INPUT_FX (X);
    CC=R0<R1 (IU); IF !CC JUMP take_native;
    /* A coalesced shortcut down/up while idle has nothing to release. */
    CC=R6==0; IF CC JUMP commit;
    /* Release at the last *applied* shortcut XY. Never use the selected
       center program's coordinates and never reload just to end a touch. */
    R0=1; B[P5+TAIL]=R0; SSYNC;
    R4=[P5+28];
    R0=R4>>8; R0=R0.B (Z);
    R1=R4>>16; R1=R1.B (Z);
    R2=516 (X); R0*=R2; R1*=R2;
    R2=0;
    INVOKE 0xade58e
    JUMP clear_primary;
take_native:
    R0=B[P5+NATIVE_PROGRAM] (Z);
    R1=B[P5+PRIMARY_PROGRAM] (Z);
    CC=R0==R1; IF CC JUMP restore_gate;
    R4=R0;
    CALL load_one;
    /* A delayed center load must still have the material played while
       the shortcut was ringing for the retrospective loopers. */
    R0=R4;
    CALL prime_primary;
restore_gate:
    R0 = B[P5+NATIVE] (Z);
    CC = BITTST(R0,1);
    R0 = CC;
    INVOKE 0xadca28
    R0 = B[P5+NATIVE_X] (Z);
    R1 = B[P5+NATIVE_Y] (Z);
    R2 = 516 (X);
    R0 *= R2;
    R1 *= R2;
    R2 = B[P5+NATIVE] (Z);
    CC = BITTST(R2,2);
    R2 = 0xffff (Z);
    R3 = 0;
    IF !CC R2 = R3;
    INVOKE 0xade58e
    R0 = B[P5+NATIVE_DEPTH_KNOWN] (Z);
    CC = R0 == 0;
    IF CC JUMP native_ready;
    R1 = B[P5+NATIVE_DEPTH] (Z);
    ADDR R0, 0xff803b6c
    INVOKE 0xe9d6a6
native_ready:
    R0=0; B[P5+TAIL]=R0;
    R1=B[P5+NATIVE] (Z);
    CC=BITTST(R1,2); R1=CC; B[P5+PAD_USED]=R1;
clear_primary:
    R0 = 0;
    B[P5+PRIMARY] = R0;
commit:
    R0=B[P5+LOADING] (Z);
    CC=R0==0; IF CC JUMP finished_load;
    R0=64; B[P5+36]=R0;
    R0=0; B[P5+LOADING]=R0; SSYNC;
finished_load:
    [P5+28]=R7;
    R0=[P5+20]; R0+=1; [P5+20]=R0;
service_done:
    SP += 12;
    (R7:4,P5:3) = [SP++];
    UNLINK;
no_work:
    RTS;

load_one:
    LINK 12;
    R1=1; B[P5+LOADING]=R1;
    SSYNC;
    INVOKE PRIMARY_LOADER
    R1=[P5+24]; R1+=1; [P5+24]=R1;
    UNLINK; RTS;
primary_position:
    LINK 12;
    R0 = R7 >> 8;
    R0 = R0.B (Z);
    R1 = R7 >> 16;
    R1 = R1.B (Z);
    R2 = 516 (X);
    R0 *= R2;
    R1 *= R2;
    R2 = 0xffff (Z);
    INVOKE 0xade58e
    UNLINK;
    RTS;

stock_load_gate:
    ADDR P0, STATE
    R1=B[P0+PRIMARY] (Z);
    CC=R1==0; IF !CC JUMP defer;
    /* Browsing changes the selected number, not a ringing shortcut.
       Tone programs (87..120) request the foreground restore explicitly. */
    R1=B[P0+TAIL] (Z);
    CC=R1==0; IF !CC JUMP defer;
    ADDR P1, PRIMARY_LOADER
    JUMP (P1);
defer:
    RTS;
.balign 4
