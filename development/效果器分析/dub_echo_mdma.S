.text
/* Synchronous model of the two 16-bit memory-to-memory DMA chains used
   by the factory FX loop. The descriptors and their audio data are
   produced and consumed by the original Blackfin instructions. */
.org 0
write_prior:
 /* The engine writes zero to both channel configurations when the
    current graph has no external delay memory transfers. */
 CC = !BITTST(R0,0);
 IF CC JUMP advance_write;
 CC = !BITTST(R1,0);
 IF CC JUMP fault;
 [--SP] = RETS;
 [--SP] = (R7:0,P5:0);
 R0 = R2;
 R1 = R3;
 CALL copy_descriptors;
 (R7:0,P5:0) = [SP++];
 RETS = [SP++];
advance_write:
 P5 += 8;
 P4 = [FP-8];
 RTS;
.org 0x40
read_next:
 CC = !BITTST(R2,0);
 IF CC JUMP advance_read;
 CC = !BITTST(R3,0);
 IF CC JUMP fault;
 [--SP] = RETS;
 [--SP] = (R7:0,P5:0);
 CALL copy_descriptors;
 (R7:0,P5:0) = [SP++];
 RETS = [SP++];
advance_read:
 P5 += 4;
 RTS;
.org 0x80
copy_descriptors:
 /* R0/R1 point to the source/destination lists. Each descriptor is
    next pointer, sample address, 16-bit config, 16-bit sample count.
    Flow zero terminates the chain after the current transfer. */
 P0 = R0;
 P1 = R1;
 R7 = 64 (X);
desc:
 CC = R7 == 0;
 IF CC JUMP fault;
 R7 += -1;
 R0 = W[P0 + 8] (Z);
 R1 = W[P1 + 8] (Z);
 CC = !BITTST(R0,0);
 IF CC JUMP done;
 CC = !BITTST(R1,0);
 IF CC JUMP fault;
 R6 = R0 >> 12;
 P2 = [P0 + 4];
 P3 = [P1 + 4];
 R0 = W[P0 + 10] (Z);
 R1 = W[P1 + 10] (Z);
 CC = R0 == R1;
 IF !CC JUMP fault;
 P4 = R0;
 CC = P4 == 0;
 IF CC JUMP fault;
 LSETUP(move,save) LC0 = P4;
move:
 R0 = W[P2++] (Z);
 W[P3] = R0.L;
save:
 P3 += 2;
 CC = R6 == 0;
 IF CC JUMP done;
 P0 = [P0];
 P1 = [P1];
 CC = P0 == 0;
 IF CC JUMP fault;
 CC = P1 == 0;
 IF CC JUMP fault;
 JUMP desc;
done:
 RTS;
fault:
 EXCPT 1;
