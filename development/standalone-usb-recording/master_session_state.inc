/* Session state owned by the Standalone audio bridge. The foreground UART
   publishes phase; the audio callback owns the token and capture countdown. */
.equ SESSION_SEED,           0
.equ SESSION_FLAGS,          4
.equ SESSION_FILL,           8
.equ SESSION_PREFIX,         12
.equ SESSION_RX_BUFFER,      16
.equ SESSION_PINNED_GAIN,    40
.equ SESSION_NEXT,           44
.equ SESSION_CAPTURE_WAIT,   48
.equ SESSION_STOPPING,       52
.equ SESSION_DRY_WAIT,       56
.equ SESSION_START_RETRIES,  60
.equ SESSION_CONTEXT_BYTES,  60
.equ MASTER_WIRE_SETTLE_BLOCKS, 2
.equ MASTER_DRY_SETTLE_BLOCKS, 4
.equ MASTER_INITIAL_RETRIES, 7

/* Foreground and USB-event state, after the existing loader-ready word. */
.equ SESSION_USB_FRAME,      0x44
.equ SESSION_FRAME_TICK,     0x48
.equ SESSION_UART_TICK,      0x4c
.equ SESSION_FRAME_STATE,    0x50
.equ SESSION_CLAIMED_OPEN,   0x54
.equ SESSION_USB_OPEN,       0x58
.equ SESSION_SUPERVISED_BYTES, 0x5c
