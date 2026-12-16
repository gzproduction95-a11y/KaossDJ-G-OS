#define EVENT STOCK_FN(void (*)(uint32_t), 0xea61)
#define BPM U16(0x20000e94)
#define PROGRAM U8(0x20000e71)
#define HOLD (U8(0x20000f0b)&1)
#define S state
static void boot_effects(void) {
    if (!S->fx_set && U8(0x20000e7b)) {
        S->fx_set=1;
        if (!(U8(0x20000f9f)&2)) EVENT(0x7f003d00);
        if (!(U8(0x2000105b)&2)) EVENT(0x7f006c00);
    }
}
static void show(uint32_t label) {
    if (U32(DISPLAY_PTR)!=(uintptr_t)S->display)
        S->previous_display=U32(DISPLAY_PTR);
    for(unsigned i=0;i<10;i+=2)S->display[i]=label;
    S->display_until=U32(TIMER_TICK)+2800;
    U32(DISPLAY_PTR)=(uintptr_t)S->display;
}
static void cancel(void){
    S->pending=0;
    S->beat=0;
}
void panel_event(uint32_t event) {
    initialize_once();
    unsigned key=(uint8_t)(event>>8),down=event>>24;
    unsigned keys=U32(PANEL_KEYS);
    if(key==7){
        if(down){
            unsigned prog=PROGRAM;
            if(prog>=65 && prog<=85 && ((S->clock.playing && S->clock.bpm100)||S->mode==2)){
                S->pending=prog;
                S->held=0;
                return;
            }
        }else if(S->pending){
            if(HOLD) S->held=1;
            else cancel();
            return;
        }
    }
    if(key==0x1b){
        if(!down){
            if(S->combo&8){
                S->mode=S->preview;
                for(unsigned i=0;i<sizeof(S->clock);++i)((volatile uint8_t*)&S->clock)[i]=0;
                S->spp_bytes=S->out_pulse=0;
                S->fraction=0;
                S->due=U32(TIMER_TICK);
                cancel();
            }else if(!S->combo){EVENT(0x7f001b00);EVENT(0x1b00);}
            S->combo&=0x13;
        }
        return;
    }
    unsigned bit=key==0x2b?1:key==0x5a?2:key==0x17?16:0;
    if(!down && (S->combo&bit)){S->combo^=bit;return;}
    if(down && bit && (keys&SOURCE_MODE_KEY)){
        if(bit==16){
            S->combo|=24;
            unsigned m=S->preview=(S->preview+1)&3;
            uint32_t label=m==0?0x6f3c7800:m==1?0x064c00:m==2?0x3f3c7800:0x3f696900;
            show(label);
        }else{
            S->combo|=4|bit;
            S->sources^=bit;
            show((bit==1?0x6f000000:0x7c000000)|(S->sources&bit?0x403e00:0x404800));
        }
        return;
    }
    // Reserve Tap + Load without forwarding either mute gesture.
    if(down && bit && bit!=16 && S->tap[2]){
        S->combo|=bit;
        S->tap[2]=2;
        return;
    }
    if(key==0x17 || (key==6 && (keys&(1u<<29)) && S->tap[2])){
        STOCK_FN(void (*)(unsigned,unsigned,uint32_t *,int),0xdbd1)(key,down,S->tap,
            S->mode==1 || S->clock.bpm100);
        return;
    }
    EVENT(event);
}
static void clock_byte(uint8_t *packet){
    struct TempoClock *c=&S->clock;
    uint32_t now=U32(TIMER_TICK);
    unsigned byte=packet[1];
    if(byte!=248 || packet[0]!=15){
        if(packet[0]==3 || byte==250 || byte==251 || byte==252)cancel();
    }else if(c->bpm100 && (now-c->last_tick)*c->bpm100>1650000u){
        c->playing=false;
        cancel();
    }
    unsigned previous=c->pulse_in_beat;
    tempo_midi(c,packet,now);
    if(packet[0]==15 && byte==248 && c->playing && c->pulse_in_beat==1 && !previous)S->beat=1;
}
static void service_beat(uint32_t now) {
    if(S->mode==2){
        int32_t delta=now-S->due;
        unsigned bpm=BPM;
        if(delta>=0 && bpm>=4000 && bpm<=30000 &&
           (delta>=12 || !U8(0x200018bf))){
            if(delta>32)S->due=now;
            unsigned x=S->fraction+1000000;
            S->due+=x/bpm;
            S->fraction=x%bpm;
            if(U8(USB_CONFIGURED)==1 && U16(0x200018be)==1)
                STOCK_FN(void (*)(int,int),0xb271)(0,248);
            if(!S->out_pulse) S->beat=1;
            if(++S->out_pulse==24) S->out_pulse=0;
        }
    }else if(!S->clock.playing)cancel();
    unsigned p=S->pending;
    if(p){
        if(p!=PROGRAM || (S->held&&!HOLD)) cancel();
        else if(S->beat){
            cancel();
            EVENT(0x7f000700);
            if(S->held)EVENT(0x700);
        }
    }
    S->beat=0;
}
