/* Foreground call: R0 points to the private seal context, R1 is the
   host-requested byte offset. Never do more than one seal slice or one
   enqueue attempt. Return zero when the foreground should try later. */
.text
.global trace_background_step
trace_background_step:
    LINK 0;
    [--SP] = (R7:6);
    SP += -12;
    R6 = R0;
    R7 = R1;
    .short 0xe3ff
    .short ((0xe7fd00-0xe7ff98-(.-trace_background_step-2))/2)
    CC = R0 == 1;
    IF !CC JUMP .Ldone;
    R0 = R6;
    R1 = R7;
    .short 0xe3ff
    .short ((0xe7fe00-0xe7ff98-(.-trace_background_step-2))/2)
.Ldone:
    SP += 12;
    (R7:6) = [SP++];
    UNLINK;
    RTS;
