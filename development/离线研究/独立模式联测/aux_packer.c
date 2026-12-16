// Offline benchmark only. No device registers, USB stack, interrupt handler or reset vector.
#include <stdint.h>
#include <stddef.h>
#ifndef TABLE_TEST
#define TABLE_TEST 0x30000
#endif
typedef uint8_t u8;
typedef uint32_t u32;
typedef struct {
#ifdef SHARED_STATE
    // Overlay only the previous sample ring and unused bytes after DuplexState.
    u8 header[16], lane[64][12], first[236];
    u8 preserve[132]; // includes clock, buttons, display, phase and MIDI parser
    u8 other[2][236], phones[100][4];
#else
    u8 phones[100][4];
    u8 serial[3][236];
    u8 lane[64][12];
#endif
    u8 lengths[3], head, pos, put, count;
    u8 hp_read, hp_count, next;
    u8 control[8], used, owner[3];
    volatile u8 published;
#ifdef SHARED_STATE
    u8 reserved[1];
#else
    u8 reserved[149];
#endif
} Work;
_Static_assert(sizeof(Work)==2048, "model memory budget");
#ifdef SHARED_STATE
_Static_assert(offsetof(Work,lane)==16 && offsetof(Work,first)==784, "bank 0");
_Static_assert(offsetof(Work,other)==1152 && offsetof(Work,phones)==1624, "banks 1/2");
_Static_assert(offsetof(Work,lengths)==2024 && offsetof(Work,published)==2046, "metadata");
#else
_Static_assert(offsetof(Work,lane)==1108, "lane offset");
_Static_assert(offsetof(Work,lengths)==1876, "metadata offset");
_Static_assert(offsetof(Work,published)==1898, "progress offset");
#endif
static inline __attribute__((always_inline)) u32 update(u32 crc, u8 byte){
    crc^=byte;
#if LUT == 8
    const u32 *table=(const u32 *)TABLE_TEST; // test-only lookup table
    return (crc>>8)^table[crc&255];
#elif LUT == 4
    const u32 *table=(const u32 *)TABLE_TEST;
    crc=(crc>>4)^table[crc&15];
    return (crc>>4)^table[crc&15];
#else
    for(unsigned i=0;i<8;i++)
        crc=(crc>>1) ^ ((0u-(crc&1))&0xedb88320u);
    return crc;
#endif
}
// Input slots are immutable after submission. The caller owns synchronization.
u32 pack48(Work *w, const u8 deck[3][588], u32 seq) {
    unsigned bank=w->next;
    if(bank>=3 || w->owner[bank] || w->count>16 || w->used>8 || w->put>=64)return 1;
    if(w->hp_read>=100 || w->hp_count>100)return 3;
    unsigned h=w->head,p=w->pos,total=0;
    if(h>=3 || p>=w->lengths[h])return 2;
    for(unsigned i=0;i<3;++i){
        unsigned n=w->lengths[h];
        if(!n)break;
        if(n>49 || n<47)return 3;
        total+=n;
        if(total>=48+p)break;
        if(++h==3)h=0;
    }
    if(total<48+p || w->hp_count<48)return 2;
    unsigned cursor=w->hp_read;
#ifdef SHARED_STATE
    u8 *wire=bank?w->other[bank-1]:w->first;
#else
    u8 *wire=w->serial[bank];
#endif
    u8 *body=wire+1;
    for(unsigned i=0;i<4;i++)body[i]=(u8)(seq>>(8*i));
    body[4]=w->used;
    for(unsigned i=0;i<8;i++)body[5+i]=i<w->used?w->control[i]:0;
    unsigned put=w->put;
    u32 crc=~0u,tag=12*seq;
    for(unsigned i=0;i<48;i++){
        const u8 *src=deck[w->head]+12*w->pos;
        const u8 *hp=w->phones[cursor];
        u8 *out=w->lane[put];
        unsigned nibble=tag>>(4*(i&3));
        unsigned low=(src[0]&3)|((src[3]&3)<<2);
        if(i&1)body[13+i/2]|=low<<4;
        else body[13+i/2]=low;
        for(unsigned k=0;k<4;++k)body[37+i*4+k]=hp[k];
        for(unsigned k=0;k<12;++k){
            u8 b=src[k];
            if(k==0)b=(b&252)|(nibble&3);
            if(k==3)b=(b&252)|((nibble>>2)&3);
            out[k]=b;
            crc=update(crc,b);
        }
        if((i&3)==3){
            tag++;
            // Model a single producer. A reader watches this monotonically wrapping byte.
            __asm__ volatile("dmb" ::: "memory");
            w->published=(u8)(w->published+4);
        }
        put=(put+1)&63;
        if(++cursor==100)cursor=0;
        if(++w->pos==w->lengths[w->head]){
            w->lengths[w->head]=0;
            w->head=w->head==2?0:w->head+1;
            w->pos=0;
        }
    }
    w->hp_read=cursor;
    w->hp_count-=48;
    for(unsigned k=0;k<229;++k)crc=update(crc,body[k]);
    for(unsigned i=0;i<4;++i)body[229+i]=(u8)((~crc)>>(8*i));
    unsigned base=0;
    for(unsigned i=1;i<=233;++i)if(!wire[i]){
        wire[base]=(u8)(i-base);
        base=i;
    }
    wire[base]=(u8)(234-base);
    wire[234]=0;
    w->put=put;
    w->count+=48;
    w->used=0;
    w->owner[bank]=1;
    w->next=bank==2?0:bank+1;
    return 0;
}
