#define EVENT STOCK_FN(void (*)(uint32_t), 0x7781)
static void boot_effects(void) {
    if (!state->fx_set && U8(0x20000e7b)) {
        state->fx_set=1;
        if (!(U8(0x20000f9f)&2)) EVENT(0x7f003d00);
        if (!(U8(0x2000105b)&2)) EVENT(0x7f006c00);
    }
}
void panel_event(uint32_t event) {
    initialize_once();
    unsigned key=(uint8_t)(event>>8);
    unsigned down=event>>24;
    if (key==0x1b) {
        if (!down) {
            if (!state->combo) { EVENT(0x7f001b00); EVENT(0x1b00); }
            state->combo&=3;
        }
        return;
    }
    unsigned bit=key==0x2b?1:key==0x5a?2:0;
    if (!down && (state->combo&bit)) {
        state->combo^=bit;
        return;
    }
    if (down && bit && (U32(PANEL_KEYS)&SOURCE_MODE_KEY)) {
        state->combo|=4|bit;
        state->sources^=bit;
        if (U32(DISPLAY_PTR)!=(uintptr_t)state->display)
            state->previous_display=U32(DISPLAY_PTR);
        uint32_t label = (bit==1 ? 0x6f000000 : 0x7c000000) |
                         (state->sources&bit ? 0x00403e00 : 0x00404800);
        for (unsigned i=0;i<10;i+=2) state->display[i]=label;
        state->display_until=U32(TIMER_TICK)+2800;
        U32(DISPLAY_PTR)=(uintptr_t)state->display;
        return;
    }
    EVENT(event);
}
