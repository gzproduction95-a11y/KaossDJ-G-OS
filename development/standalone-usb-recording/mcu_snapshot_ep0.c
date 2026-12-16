/* Local transport for a frozen, three-block MCU audio snapshot. */
#include <stdint.h>
typedef struct {
    uint32_t active, count, frame;
    uint32_t records[3][17];
    uint32_t session, busy;
} Capture;
typedef struct {
    uint32_t magic;
    uint16_t session;
    uint8_t part, committed;
    uint32_t frame;
    uint32_t tail[9];
} Reply;
typedef struct {
    uint8_t kind, command;
    uint16_t value, index, length;
} Setup;
_Static_assert(sizeof(Capture)==224 && sizeof(Reply)==48, "wire layout");
#define WORD(a) (*(volatile uint32_t *)(a))
#define BYTE(a) (*(volatile uint8_t *)(a))
#define SLOT WORD(0x20001c24)
#define STOCK ((uint32_t)SNAPSHOT_ORIGINAL)
#define ACTIVE ((uint32_t)(SNAPSHOT_ENTRY+1))
#define NATIVE_VOID(address) ((void (*)(void))(address))
#define FENCE() __asm__ volatile ("dmb" ::: "memory")

void snapshot_ep0(void) {
    volatile Setup *q=(void *)0x20002698;
    if (q->command!=0xdc || (BYTE(0x20002b28)&8) || BYTE(0x20000e70)) {
        NATIVE_VOID(SNAPSHOT_NEXT)();
        return;
    }
    uint32_t sid=q->value, part=q->index;
    uint32_t length=(part>0 && part<7) ? 48 : 16;
    if (q->kind!=0xc0 || sid==0 || sid>16383 || part>8 || q->length!=length ||
        BYTE(0x20004338)!=1) goto reject;
    volatile Capture *ctx=(void *)SNAPSHOT_CONTEXT;
    Reply *reply=(void *)SNAPSHOT_SCRATCH;
    uint32_t count,frame,saved_mask;
    __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(saved_mask) :: "memory");
    uint32_t owner=SLOT;
    if (part==7 && owner==STOCK) {
#ifdef TRACE_MAILBOX
        volatile uint32_t *box=(void *)TRACE_MAILBOX;
        box[1]=box[2]=box[4]=box[8]=0;
#endif
        ctx->active=1; ctx->count=0; ctx->frame=0; ctx->session=sid;
#ifdef SNAPSHOT_DEFERRED
        ctx->busy=2;
#else
        ctx->busy=0;
#endif
        FENCE();
        SLOT=ACTIVE;
    } else if (owner!=ACTIVE || ctx->session!=sid || ctx->active!=1) {
        goto unlock_reject;
    }
    count=ctx->count; frame=ctx->frame;
    if (part==8) {
        if (ctx->busy & 1) goto unlock_reject;
        SLOT=STOCK;
        ctx->active=0;
        FENCE();
    }
    __asm__ volatile("msr primask,%0" :: "r"(saved_mask) : "memory");
    if (length==48) {
        if (count!=3) goto reject;
        uint32_t half=part-1;
        const volatile uint32_t *record=ctx->records[half/2];
        frame=record[0];
        const volatile uint32_t *source=record+1+8*(half&1);
        for (unsigned i=0; i<8; ++i) reply->tail[i]=source[i];
    }
#ifdef SNAPSHOT_DUAL_RX
    reply->magic=0x31524d4b; /* KMR1: two decoded receive pairs */
#else
    reply->magic=0x31534d4b; /* KMS1: original input and gained output */
#endif
    reply->session=(uint16_t)sid; reply->part=(uint8_t)part; reply->committed=(uint8_t)count;
    reply->frame=frame;
    uint32_t crc=~0u;
    const uint8_t *data=(void *)reply;
    for (unsigned i=0; i<length-4; ++i) {
        crc ^= data[i];
        for (unsigned bit=0; bit<8; ++bit)
            crc=(crc>>1)^((0u-(crc&1u))&0xedb88320u);
    }
    reply->tail[(length-16)/4]=~crc;
    WORD(0x2000266c)=(uint32_t)(uintptr_t)reply;
    WORD(0x20002670)=length;
    ((void (*)(uint32_t,const void *,uint32_t))0x8a39)(0,reply,length);
    return;
unlock_reject:
    __asm__ volatile("msr primask,%0" :: "r"(saved_mask) : "memory");
reject:
    NATIVE_VOID(0x8bd7)();
}
