#define DUAL_DECK 1
#include "../duplex_mcu.c"
_Static_assert(sizeof(struct DuplexState) <= 2048, "playback storage");
