#include <stdbool.h>
#include <stdint.h>
#define U8(a) (*(volatile uint8_t*)(a))
#define U32(a) (*(volatile uint32_t*)(a))
#define NATIVE_PACKET ((void (*)(const uint8_t*,unsigned))0xc7a3)
#define TICKS U32(0x20004364)
#define PROGRAM U8(0x20000e71)
#define HOLD (U8(0x20000f0b)&1u)
#define BIT(n) (1u<<(n))
#define INPUT_FX 86u
#define MODIFIERS (BIT(2)|BIT(27))
#define SHIFTED (U32(0x20001ba4) & MODIFIERS)
#define ASSIGN_TICKS 2400u
enum { CENTRAL=1, LEFT, RIGHT, FIRST_KEY };
struct Wheel {uint8_t angle,fine,pitch,down;};
struct Assignment {uint32_t tick[2]; uint8_t source[2],index[2];};
struct Panel {
    uint8_t top,shown,x,y;
    uint8_t programs[16];
    uint8_t prev[12];
    struct Wheel wheel[2];
    struct Assignment assign;
    uint32_t ready; /* Loader guard at 0x200049f0 */
    uint8_t slot[2],pad,borrow,modifier;
};
_Static_assert(sizeof(struct Panel)==64 && __builtin_offsetof(struct Panel,ready)==52,"size");
static struct Panel *const panel=(struct Panel *)PANEL_STATE;
/* Native XY uses unframed CCs exclusively. Reserve the unused framed
   owner 1 for the two Shift keys. Only one owner is audible. The physical
   identities remain 10/11 for priority, display and host observation. */
static unsigned wire_id(unsigned s) {return s>=10 ? 1:s;}
static void frame(unsigned s,unsigned fx,unsigned x,unsigned y){
    uint8_t b[]={0xb6,0x78,s,0xb6,12,x,0xb6,13,y,0xb6,14,fx-1};
    NATIVE_PACKET(b,fx?12:9);
}
/* The second byte of each factory event record names its lamp bit.
   Use the original masked writer to preserve adjacent Cue and FX lamps. */
static __attribute__((noinline)) void lamp(unsigned key, bool down){
    unsigned id = key == 0x3f ? 0x49 : key == 0x6e ? 0x63 : U8(0x20003b61 + 4 * key);
    ((void (*)(unsigned,unsigned,unsigned))0x524f)(id,BIT(id&31),down);
}
static void redraw(void){ ((void (*)(void))0x601d)(); }
/* One node per physical contact, no finite generation number or voice counter. */
static __attribute__((noinline)) void change(unsigned s,bool down){
    unsigned old=panel->top;
    uint8_t *p=&panel->top;
    while(*p && *p!=s)p=&panel->prev[*p];
    if(down){
        if(*p)return;
        panel->prev[s]=old;
        panel->top=s;
    }else{
        if(!*p)return;
        *p=panel->prev[s];
        if(old!=s)return;
        s=panel->top;
    }
    unsigned fx=0;
    if(s>=LEFT){
        unsigned k=s+4,x=panel->x,y=panel->y;
        if(s<=RIGHT){
            unsigned side=s-LEFT;
            k=panel->slot[side];
            x=panel->wheel[side].fine>>1;
            y=panel->wheel[side].pitch;
        }
        else if(!panel->pad){x=y=64;}
        fx=panel->programs[k];
        frame(wire_id(s),fx,x,y);
    }else if(old>=LEFT){
        uint8_t b[]={0xb6,0x78,16+wire_id(old)};
        NATIVE_PACKET(b,3);
    }else return;
    panel->shown=fx;
    redraw();
}
void panel_packet(const uint8_t *bytes,unsigned count){
    unsigned s=panel->top;
    if(bytes[0]==0xc6 && bytes[1]>=86 && s>=LEFT){
        panel->top=0;
        panel->shown=0;
        redraw();
    }
    if(bytes[0]==0xb6 && count==3){
        unsigned k=bytes[1],v=bytes[2];
        if(k==12 || k==13){
            if(k==12)panel->x=v;else panel->y=v;
            if(s>=FIRST_KEY){
                frame(32+wire_id(s),0,panel->x,panel->y);
                return;
            }
        }
        if(k==0x5c){
            if(panel->borrow)return;
            NATIVE_PACKET(bytes,count);
            if(v || !HOLD)change(CENTRAL,v!=0);
            return;
        }
        if(k==0x5f && !v && !panel->pad)change(CENTRAL,false);
    }
    NATIVE_PACKET(bytes,count);
}
static unsigned quarter(unsigned side, unsigned angle)
{
    /* Captured top centers. The clockwise 3 o'clock anchors confirm
       direction on both sides. The other two centers are estimated. */
    unsigned from_top = angle + 255 + 32 - (side ? 102 : 93);
    if (from_top >= 255)
        from_top -= 255;
    return from_top >> 6;
}

static void adjust_wheel(unsigned side, unsigned key, unsigned value)
{
    unsigned source = LEFT + side;
    struct Wheel *wheel = &panel->wheel[side];
    unsigned old = wheel->fine >> 1;
    unsigned old_y = wheel->pitch;
    if (key == 0x22 || key == 0x51) {
        wheel->pitch = value;
    } else {
        int delta = (int)value - wheel->angle;
        if (delta > 127)
            delta -= 255;
        if (delta < -127)
            delta += 255;
        wheel->angle = value;
        if (wheel->down) {
            int fine = wheel->fine + delta;
            if (fine < 0)
                fine = 0;
            if (fine > 254)
                fine = 254;
            wheel->fine = fine;
        }
    }
    unsigned x = wheel->fine >> 1;
    if ((panel->top == source) && (old != x || old_y != wheel->pitch))
        frame(32+source, 0, x, wheel->pitch);
}

static __attribute__((noinline)) void end_assignment(unsigned side)
{
    panel->assign.source[side] = 0;
    if (U8(0x200028dc) == 8 + side) {
        U8(0x200028dc) = 0;
        ((void (*)(void))0x601d)();
    }
}

static void poll_assignment(void)
{
    if (U8(0x20000e70) || U32(0x20004a40) != 1)
        return;
    if ((unsigned)U8(0x200028dc) - 8 < 2 && !U32(0x200028e0))
        *(volatile uint16_t *)0x200028f2 = 0;  /* Third flash ended lit. */
    if (!SHIFTED) return;
    for (unsigned side = 0; side < 2; ++side) {
        struct Assignment *pending = &panel->assign;
        uint8_t source = pending->source[side];
        if (source && source < 128 &&
            TICKS - pending->tick[side] >= ASSIGN_TICKS) {
            unsigned program = PROGRAM;
            pending->source[side] = source | 128;
            if (program < INPUT_FX) {
                panel->programs[pending->index[side]] = program + 1;
                ((void (*)(unsigned))0xf1f5)(side);
            }
        }
    }
}

static void target(unsigned side, unsigned source, unsigned index, bool down)
{
    struct Assignment *pending = &panel->assign;
    if (down) {
        if (SHIFTED) {
            pending->source[side] = source;
            pending->tick[side] = TICKS;
            pending->index[side] = index;
        } else {

            if (panel->programs[index] && PROGRAM<INPUT_FX){
                if(source<=RIGHT)panel->slot[side]=index;
                change(source,true);
            }
        }
    }else{
        if((pending->source[side]&127)==source)end_assignment(side);
        change(source,false);
    }
}
void panel_event(uint32_t event){
    if(event==(UINT32_MAX&~255u)){poll_assignment();return;}
    unsigned key=(event>>8)&255, value=event>>24;
    if(key==7){
        if(value && !panel->pad) panel->borrow=panel->top>=FIRST_KEY;
        panel->pad=value!=0;
        if(!value && panel->borrow){
            ((void (*)(uint32_t))T4_PANEL_EVENT)(event);
            panel->borrow=0;
            return;
        }
    } else if (key == 0x27 || key == 0x56) {
        unsigned side = key == 0x56;
        struct Wheel *wheel = &panel->wheel[side];
        if (wheel->down != (value != 0)) {
            wheel->down = value != 0;
            wheel->fine = 128;
            target(side, LEFT + side, side * 4 + quarter(side, wheel->angle), wheel->down);
        }
        return;
    } else if (key == 0x28 || key == 0x57 || key == 0x22 || key == 0x51) {
        adjust_wheel(key == 0x57 || key == 0x51, key, value);
        if(key==0x28||key==0x57)return;
    } else if ((key >= 0x40 && key <= 0x42) || (key >= 0x6f && key <= 0x71)) {
        unsigned side = key >= 0x6f;
        unsigned offset = key - (side ? 0x6f : 0x40) + 3 * side;
        lamp(key, value != 0);
        target(side, FIRST_KEY + offset, 8 + offset, value != 0);
        return;
    } else if (key == 0x3f || key == 0x6e) {
        unsigned side = key == 0x6e;
        lamp(key, value != 0);
        target(side, 10 + side, 14 + side, value != 0);
        return;
    } else if (key == 0x4e || key == 0x7d) {
        /* Either Mode is the global assignment modifier. Cancel only on last up. */
        lamp(key, value != 0);
        bool held = SHIFTED != 0;
        if (panel->modifier == held) return;
        panel->modifier = held;
        if (!held) {
            end_assignment(0);
            end_assignment(1);
        }
        /* The native engine also uses Shift for Depth, Scale and Key.
           Send a single balanced pair even if the modifier changes hands. */
        /* The stock Shift handler queues a second event that also writes
           both lamps. The stock lookup treats 0xff as no lamp.
           Leave it disconnected in Standalone; lamp() uses the original IDs for both physical Shift keys. */
        U8(0x20003b61 + 4 * 0x3f)=255;
        U8(0x20003b61 + 4 * 0x6e)=255;
        event = held ? 0x7f003f00 : 0x00003f00;
    }
    ((void (*)(uint32_t))T4_PANEL_EVENT)(event);
}
