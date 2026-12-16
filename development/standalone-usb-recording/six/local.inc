// A and B are selected after capture has queued its pre-gain pair.
bool duplex_local(void) {
    initialize_once();
    STOCK_FN(void (*)(void),0xdfbd)();
    struct Playback *p=&state->playback;
    if (U8(USB_CONFIGURED)!=1 || U8(PLAYBACK_ALTERNATE)!=2) {
        p->consumed=p->produced;
        p->primed=false;
        return false;
    }
    uint32_t i=p->consumed, n=p->produced-i;
    if (STOCK_FN(unsigned (*)(unsigned),0xcec5)(1)) {
        unsigned bytes=STOCK_FN(unsigned (*)(void),0xcee7)();
        const uint32_t *src=STOCK_FN(const uint32_t *(*)(unsigned),0xcef3)(0);
        if (bytes<=588 && bytes%12==0 && n+bytes/12<=128) {
            for (unsigned k=0;k<bytes;k+=12) {
                uint32_t *dst=p->ring[(i+n++)&127];
                dst[0]=*src++; dst[1]=*src++; dst[2]=*src++;
            }
            p->produced=i+n;
        }
        STOCK_FN(void (*)(void),0xcf09)();
    }
    if (n>=72) p->primed=true;
    if (n<4) p->primed=false;
    unsigned phase=U32(SESSION+4);
    unsigned mask=phase>=3 && phase<10 && !U32(SESSION+52)?state->sources:0;
    if(phase>=3 && phase<10 && !U32(SESSION+52) && U8(0x20005967)==6){
        return STOCK_FN(bool (*)(struct Playback*,unsigned,unsigned),0xfb5d)(p,i,mask);
    }
    uint32_t *in=(uint32_t *)(AUDIO_STATE+0x14c);
    for(unsigned frame=0;frame<4;++frame){
        const uint32_t *src=p->ring[i&127];
        uint32_t x=p->primed?src[0]:0,y=p->primed?src[1]:0,z=p->primed?src[2]:0;
        if(mask&1){ in[0]=x<<8; in[1]=((x>>24)|(y<<8))<<8; }
        if(mask&2){ in[2]=((y>>16)|(z<<16))<<8; in[3]=z&~255u; }
        in+=4;
        i+=p->primed;
    }
    p->consumed=i;
    if (!(mask&1)) return false;
    STOCK_FN(void (*)(void),0x8101)();
    playback_mark_block((uint32_t *)(AUDIO_STATE+0x18c));
    return true;
}
