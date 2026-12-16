/* T5 UART decode and foreground FX control. Only the foreground job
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
   NATIVE bits: physical pad, HOLD, latched effect. Primary owner == 1
   means a framed central source; owner >=2 means a temporary wheel/key. */
.equ RX_HEADER, 0
.equ RX_PHASE, 1
.equ RX_X, 2
.equ RX_Y, 3
.equ NATIVE, 4
.equ NATIVE_PROGRAM, 5
.equ NATIVE_X, 6
.equ NATIVE_Y, 7
.equ PRIMARY, 8
.equ SHADOW, 9
.equ SHADOW_FIRST, 10
.equ NATIVE_DEPTH, 11
.equ PRIMARY_PROGRAM, 12
.equ NATIVE_DEPTH_KNOWN, 13
.equ LOADING, 14
.equ WAKE, 15
.equ GENERATION, 16
.equ PRIMARY_GEN, 20
.equ SHADOW_GEN, 24
.equ PRIMARY_MSG, 28
.equ SHADOW_MSG, 32
.equ DEFERRED_TONE, 36
.equ SHADOW_PROGRAM, 37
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
    R1 = INPUT_FX (X);
    CC = R5 < R1 (IU);
    IF !CC JUMP end_tone;
    /* Re-evaluate a live native pad during a selection change. A
       borrowed primary owns its own program until release. */
    R0 = B[P5+SHADOW] (Z);
    CC = R0 == 0;
    IF CC JUMP pass_ordinary;
    R0 = B[P5+PRIMARY] (Z);
    CC = R0 == 0;
    IF !CC JUMP pass_ordinary;
    R0 = B[P5+LOADING] (Z);
    CC = R0 == 0;
    IF !CC JUMP pass_ordinary;
    CALL publish;
    JUMP pass_ordinary;
end_tone:
    R0 = B[P5+PRIMARY] (Z);
    R1 = B[P5+SHADOW] (Z);
    R0 = R0 | R1;
    R1 = B[P5+LOADING] (Z);
    R0 = R0 | R1;
    R1 = B[P5+WAKE] (Z);
    R0 = R0 | R1;
    CC = R0 == 0;
    IF CC JUMP pass_ordinary;
    /* Selecting a factory tone ends temporary input-FX ownership.
       Native C6 still reaches its original selection/debounce path. */
    ADDR P0, MAILBOX
    P0 += 8;
    R1 = 9;
    R0 = 0;
clear_inputs:
    [P0]=R0;
    P0 += 8;
    R1 += -1;
    CC = R1 == 0;
    IF !CC JUMP clear_inputs;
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
    /* 0x7e is the original T4 chain. Suppress arming only while
       this controller already owns a dynamic graph. */
    R1 = 0x7e (X);
    CC = R2 == R1;
    IF !CC JUMP pass_ordinary;
    R1 = B[P5+PRIMARY] (Z);
    R0 = B[P5+SHADOW] (Z);
    R1 = R1 | R0;
    R0 = B[P5+LOADING] (Z);
    R1 = R1 | R0;
    CC = R1 == 0;
    IF CC JUMP pass_ordinary;
    JUMP consumed;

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
    /* Latest desired state per source. A failed event-pool allocation
       cannot lose a transition; the foreground also services it after
       an ordinary queued job. Nine positions never occupy nine slots. */
    R4 = R1.B (Z);
    R3 = 0x21 (X);
    CC = R4 < R3 (IU);
    IF !CC JUMP mailbox_xy;
    R3 = 0x11 (X);
    CC = R4 < R3 (IU);
    IF !CC JUMP mailbox_stop;
    R0 = B[P5+NATIVE_PROGRAM] (Z);
    R2 = INPUT_FX (X);
    CC = R0 < R2 (IU);
    IF !CC JUMP consumed;
    CALL mailbox_address;
    [P3+4] = R1;
    R0 = [P5+GENERATION];
    R0 += 1;
    CC = R0 == 0;
    R2 = 1;
    IF CC R0 = R2;
    [P5+GENERATION] = R0;
    SSYNC;
    [P3] = R0;
    JUMP wake_worker;
mailbox_stop:
    R4 += -0x10;
    CALL mailbox_address;
    R0 = 0;
    [P3] = R0;
    JUMP wake_worker;
mailbox_xy:
    R4 += -0x20;
    CALL mailbox_address;
    R0 = [P3];
    CC = R0 == 0;
    IF CC JUMP consumed;
    R0 = [P3+4];
    R0 >>= 24;
    R0 <<= 24;
    R1 >>= 8;
    R1 <<= 8;
    R1 = R1 | R0;
    R1 = R1 | R4;
    [P3+4] = R1;
wake_worker:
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
    JUMP pass_if_native;
save_y:
    B[P5+NATIVE_Y] = R2;
    JUMP pass_if_native;
save_depth:
    B[P5+NATIVE_DEPTH] = R2;
    R3 = 1;
    B[P5+NATIVE_DEPTH_KNOWN] = R3;
    JUMP pass_if_native;

native_touch:
    R0 = B[P5+NATIVE] (Z);
    R1 = 64 (X);
    CC = R2 < R1 (IU);
    IF CC JUMP native_touch_up;
    BITSET(R0,0);
    BITSET(R0,2);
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
    /* Native changes are published synchronously here only when no
       borrowed primary is in use. The stock gate still reaches its
       original deferred CC job in that case. */
    R1 = B[P5+PRIMARY] (Z);
    CC = R1 == 0;
    IF !CC JUMP consumed;
    CALL publish;
    JUMP pass_ordinary;

pass_if_native:
    R0 = B[P5+PRIMARY] (Z);
    CC = R0 == 0;
    IF !CC JUMP consumed;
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
    ADDR P4, MAILBOX
    R0 = 0;
    B[P5+WAKE] = R0;
    SSYNC;
    R6 = 24 (X);
next_action:
    CC = R6 == 0;
    IF CC JUMP service_done;
    R6 += -1;
    R0 = B[P5+NATIVE_PROGRAM] (Z);
    R1 = INPUT_FX (X);
    CC = R0 < R1 (IU);
    IF CC JUMP check_primary;
    R4 = B[P5+SHADOW] (Z);
    CC = R4 == 0;
    IF !CC JUMP release_owner;
check_primary:
    R4 = B[P5+PRIMARY] (Z);
    CC = R4 == 0;
    IF CC JUMP check_shadow;
    CALL mailbox_address;
    R0 = [P3];
    R1 = [P5+PRIMARY_GEN];
    CC = R0 == R1;
    IF !CC JUMP release_owner;
check_shadow:
    R4 = B[P5+SHADOW] (Z);
    CC = R4 == 0;
    IF CC JUMP find_begin;
    CALL mailbox_address;
    R0 = [P3];
    R1 = [P5+SHADOW_GEN];
    CC = R0 == R1;
    IF !CC JUMP release_owner;
find_begin:
    R4 = 0;
    R5 = 0;
    P0 = P4;
    P0 += 8;
    R3 = 1;
    R1 = B[P5+PRIMARY] (Z);
    R2 = B[P5+SHADOW] (Z);
find_source:
    CC = R1 == R3;
    IF CC JUMP find_next;
    CC = R2 == R3;
    IF CC JUMP find_next;
    R7 = [P0];
    CC = R7 == 0;
    IF CC JUMP find_next;
    CC = R5 == 0;
    IF CC JUMP found_earlier;
    R0 = R7 - R5;
    CC = R0 < 0;
    IF !CC JUMP find_next;
found_earlier:
    R4 = R3;
    R5 = R7;
find_next:
    P0 += 8;
    R3 += 1;
    R0 = 10 (X);
    CC = R3 < R0 (IU);
    IF CC JUMP find_source;
    CC = R4 == 0;
    IF CC JUMP update_primary;
    CALL mailbox_address;
    R7 = [P3+4];
    R0 = [P3];
    CC = R0 == R5;
    IF !CC JUMP next_action;
    R0 = R7;
    CALL apply_job;
    R0 = B[P5+PRIMARY] (Z);
    CC = R0 == R4;
    IF CC JUMP remember_primary;
    R0 = B[P5+SHADOW] (Z);
    CC = R0 == R4;
    IF CC JUMP remember_shadow;
    /* Rejected third source or legacy-owned graph: do not queue it. */
    R0 = [P3];
    CC = R0 == R5;
    IF !CC JUMP next_action;
    R0 = 0;
    [P3] = R0;
    JUMP next_action;
remember_primary:
    [P5+PRIMARY_GEN] = R5;
    [P5+PRIMARY_MSG] = R7;
    JUMP next_action;
remember_shadow:
    [P5+SHADOW_GEN] = R5;
    [P5+SHADOW_MSG] = R7;
    JUMP next_action;
release_owner:
    R0 = R4;
    R0 += 0x10;
    CALL apply_job;
    JUMP next_action;
update_primary:
    R4 = B[P5+PRIMARY] (Z);
    CC = R4 == 0;
    IF CC JUMP update_mirror;
    CALL mailbox_address;
    R7 = [P3+4];
    R0 = [P5+PRIMARY_MSG];
    CC = R0 == R7;
    IF CC JUMP update_mirror;
    [P5+PRIMARY_MSG] = R7;
    CALL xy_job;
update_mirror:
    R4 = B[P5+SHADOW] (Z);
    CC = R4 == 0;
    IF CC JUMP service_done;
    CALL mailbox_address;
    R7 = [P3+4];
    R0 = [P5+SHADOW_MSG];
    CC = R0 == R7;
    IF CC JUMP service_done;
    [P5+SHADOW_MSG] = R7;
    CALL xy_job;
service_done:
    SP += 12;
    (R7:4,P5:3) = [SP++];
    UNLINK;
no_work:
    RTS;

mailbox_address:
    ADDR P3, MAILBOX
    R0 = R4 << 3;
    P1 = R0;
    P3 = P3 + P1;
    RTS;

xy_job:
    R0 = R7 >> 8;
    R0 <<= 8;
    R1 = R4;
    R1 += 0x20;
    R0 = R0 | R1;
    JUMP apply_job;

apply_job:
    LINK 12;
    [--SP] = (R7:4,P5:3);
    SP += -12;
    R7 = R0;
    R4 = R7.B (Z);
    ADDR P5, STATE
    R0 = 0x21 (X);
    CC = R4 < R0 (IU);
    IF !CC JUMP change_xy;
    R0 = 0x11 (X);
    CC = R4 < R0 (IU);
    IF !CC JUMP stop_effect;
    /* The old preset latch and its history are owned by T4 until it
       releases. Decline this start when its pair is active or loading. */
    ADDR P0, 0xe79100
    R0 = [P0+4];
    R1 = [P0+12];
    R0 = R0 | R1;
    CC = R0 == 0;
    IF !CC JUMP job_done;
    R0 = B[P5+PRIMARY] (Z);
    CC = R0 == R4;
    IF CC JUMP job_done;
    R1 = B[P5+SHADOW] (Z);
    CC = R1 == R4;
    IF CC JUMP job_done;
    /* Never allocate the same preset twice. Test only committed voices,
       not the idle panel selection. Keep both owner registers intact. */
    R3 = R7 >> 24;
    CC = R1 == 0;
    IF CC JUMP check_live_primary;
    R2 = B[P5+SHADOW_PROGRAM] (Z);
    CC = R2 == R3;
    IF CC JUMP job_done;
check_live_primary:
    CC = R0 == 0;
    IF CC JUMP check_live_native;
    R2 = B[P5+PRIMARY_PROGRAM] (Z);
    CC = R2 == R3;
    IF CC JUMP job_done;
    JUMP unique_program;
check_live_native:
    R2 = B[P5+NATIVE] (Z);
    CC = BITTST(R2,2);
    IF !CC JUMP unique_program;
    R2 = B[P5+NATIVE_PROGRAM] (Z);
    CC = R2 == R3;
    IF CC JUMP job_done;
unique_program:
    CC = R4 == 1;
    IF CC JUMP start_primary;
    CC = R1 == 0;
    IF CC JUMP start_shadow;
    R1 = B[P5+NATIVE] (Z);
    CC = BITTST(R1,2);
    IF CC JUMP job_done;
start_primary:
    CC = R0 == 0;
    IF !CC JUMP job_done;
    B[P5+PRIMARY] = R4;
    CALL disarm_legacy;
    R0 = B[P5+SHADOW] (Z);
    CC = R0 == 0;
    R0 = 0;
    IF !CC R0 = R4;
    B[P5+SHADOW_FIRST] = R0;
    CALL freeze_primary;
    R0 = R7 >> 24;
    B[P5+PRIMARY_PROGRAM] = R0;
    INVOKE PRIMARY_LOADER
    R0 = R7 >> 24;
    R1 = 65 (X);
    CC = R0 == R1;
    IF CC JUMP prime_looper;
    R1 = 76 (X);
    CC = R0 == R1;
    IF CC JUMP prime_looper;
    R1 = 79 (X);
    CC = R0 == R1;
    IF CC JUMP prime_looper;
    R1 = 82 (X);
    CC = R0 == R1;
    IF !CC JUMP activate_primary;
prime_looper:
    INVOKE PRIMARY_PRIME
activate_primary:
    CALL mailbox_address;
    R0 = [P3];
    CC = R0 == R5;
    IF CC JUMP primary_ready;
    R4 += 0x10;
    JUMP stop_effect;
primary_ready:
    /* Temporary voice lifetime is controlled by the source. Restore
       the native HOLD configuration when relinquishing the voice. */
    R0 = 0;
    INVOKE 0xadca28
    CALL primary_position;
    CC = R4 == 1;
    IF CC JUMP publish_done;
    R0 = 127 (X);
    INVOKE 0xade4aa
    JUMP publish_done;
start_shadow:
    R0 = 1;
    B[P5+LOADING] = R0;
    CALL disarm_legacy;
    R0 = R7 >> 24;
    R1 = R7 >> 8;
    R1 = R1.B (Z);
    R2 = R7 >> 16;
    R2 = R2.B (Z);
    INVOKE SHADOW_LOAD
    CALL mailbox_address;
    R0 = [P3];
    CC = R0 == R5;
    IF CC JUMP shadow_ready;
    R0 = 0;
    B[P5+LOADING] = R0;
    INVOKE SHADOW_STOP
    JUMP job_done;
shadow_ready:
    R0 = R7 >> 24;
    B[P5+SHADOW_PROGRAM] = R0;
    B[P5+SHADOW] = R4;
    R0 = 0;
    B[P5+SHADOW_FIRST] = R0;
    B[P5+LOADING] = R0;
    JUMP publish_done;

change_xy:
    R4 += -0x20;
    R0 = B[P5+SHADOW] (Z);
    CC = R0 == R4;
    IF CC JUMP update_shadow;
    R0 = B[P5+PRIMARY] (Z);
    CC = R0 == R4;
    IF !CC JUMP job_done;
    CALL primary_position;
    JUMP job_done;
update_shadow:
    R0 = R7 >> 8;
    R0 = R0.B (Z);
    R1 = R7 >> 16;
    R1 = R1.B (Z);
    INVOKE SHADOW_XY
    JUMP job_done;

stop_effect:
    R4 += -0x10;
    R0 = B[P5+SHADOW] (Z);
    CC = R0 == R4;
    IF CC JUMP stop_shadow;
    R0 = B[P5+PRIMARY] (Z);
    CC = R0 == R4;
    IF !CC JUMP job_done;
    CALL freeze_primary;
    R6 = B[P5+NATIVE_PROGRAM] (Z);
    R0 = B[P5+PRIMARY_PROGRAM] (Z);
    CC = R0 == R6;
    IF !CC JUMP restore_program;
    CC = R4 == 1;
    IF CC JUMP restore_gate;
restore_program:
    R0 = R6;
    INVOKE PRIMARY_LOADER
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
    IF CC JUMP clear_primary;
    R1 = B[P5+NATIVE_DEPTH] (Z);
    ADDR R0, 0xff803b6c
    INVOKE 0xe9d6a6
clear_primary:
    R0 = 0;
    B[P5+PRIMARY] = R0;
    B[P5+SHADOW_FIRST] = R0;
    JUMP publish_done;

stop_shadow:
    R0 = 0;
    B[P5+SHADOW] = R0;
    B[P5+SHADOW_FIRST] = R0;
    CALL publish;
    INVOKE SHADOW_STOP
    R0 = B[P5+DEFERRED_TONE] (Z);
    CC = R0 == 0;
    IF CC JUMP job_done;
    R0 = 0;
    B[P5+DEFERRED_TONE] = R0;
    R0 = B[P5+PRIMARY] (Z);
    CC = R0 == 0;
    IF !CC JUMP job_done;
    R0 = B[P5+NATIVE_PROGRAM] (Z);
    R1 = INPUT_FX (X);
    CC = R0 < R1 (IU);
    IF CC JUMP job_done;
    INVOKE PRIMARY_LOADER
    JUMP job_done;

publish_done:
    CALL publish;
job_done:
    SP += 12;
    (R7:4,P5:3) = [SP++];
    UNLINK;
    RTS;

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

/* Modes: zero uses exact T4 dispatch. While dynamic effects own
   the graph, choose their order from their committed creation. */
publish:
    ADDR P0, MODE
    R0 = B[P5+SHADOW] (Z);
    R1 = B[P5+PRIMARY] (Z);
    CC = R0 == 0;
    IF CC JUMP no_shadow;
    R0 = 2;
    CC = R1 == 0;
    IF CC JUMP stock_and_shadow;
    R2 = B[P5+SHADOW_FIRST] (Z);
    CC = R2 == 0;
    IF CC JUMP write_mode;
    BITSET(R0,2);
    JUMP write_mode;
stock_and_shadow:
    R1 = B[P5+NATIVE] (Z);
    CC = BITTST(R1,2);
    IF !CC JUMP shadow_alone;
    R1 = B[P5+NATIVE_PROGRAM] (Z);
    R2 = B[P5+SHADOW_PROGRAM] (Z);
    CC = R1 == R2;
    IF CC JUMP shadow_alone;
    /* C6 requests can precede the actual load by several frames. */
    ADDR P1, 0xe79100
    R1 = [P1+8];
    R2 += 1;
    CC = R1 == R2;
    IF !CC JUMP write_mode;
shadow_alone:
    BITSET(R0,0);
    JUMP write_mode;
no_shadow:
    R0 = 0;
write_mode:
    [P0] = R0;
    SSYNC;
    RTS;

freeze_primary:
    ADDR P0, MODE
    R0 = [P0];
    R1 = 9 (X);
    R0 = R0 | R1;
    [P0] = R0;
    SSYNC;
    RTS;

disarm_legacy:
    ADDR P0, 0xe79100
    R0 = 0;
    [P0] = R0;
    SSYNC;
    RTS;

stock_load_gate:
    ADDR P0, STATE
    R1 = B[P0+PRIMARY] (Z);
    CC = R1 == 0;
    IF !CC JUMP stock_defer;
    R1 = INPUT_FX (X);
    CC = R0 < R1 (IU);
    IF CC JUMP stock_load;
    R1 = B[P0+SHADOW] (Z);
    CC = R1 == 0;
    IF CC JUMP stock_load;
    R1 = 1;
    B[P0+DEFERRED_TONE] = R1;
    JUMP stock_defer;
stock_load:
    R1 = B[P0+SHADOW] (Z);
    CC = R1 == 0;
    IF CC JUMP stock_direct;
    /* While replacing the native voice, leave the live wheel alone.
       Re-evaluate ownership only after the real loader has returned. */
    LINK 20;
    [SP+12] = P5;
    P5 = P0;
    ADDR P1, MODE
    R1 = 10 (X);
    [P1] = R1;
    SSYNC;
    INVOKE PRIMARY_LOADER
    [SP+16] = R0;
    CALL publish;
    R0 = [SP+16];
    P5 = [SP+12];
    UNLINK;
    RTS;
stock_direct:
    ADDR P1, PRIMARY_LOADER
    JUMP (P1);
stock_defer:
    RTS;
.balign 4
