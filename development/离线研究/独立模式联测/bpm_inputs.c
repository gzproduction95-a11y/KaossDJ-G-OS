// Desktop test. Two different sources per deck, 48 kHz before the effects.
// The two sums below represent mono analysis copies, never the Master.
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <math.h>
#include "BTT.h"
static float beat(int n,int bpm){
    if(!bpm)return 0;
    double t=(double)n/48000,dt=fmod(t,60./bpm);
    double z=sin(6.283185*(55*dt+2*(1-exp(-60*dt))))*.62*exp(-dt*26);
    uint32_t r=(uint32_t)n*2654435761u;
    return z+.15*exp(-fmod(t,30./bpm)*135.)*(double)(int32_t)r/2147483648.;
}
int main(void){
    int src[2][2]={{90,128},{115,140}};
    puts("deck,srcA,srcB,fx,seconds,estimated");
    for(int deck=0;deck<=1;deck++)for(int a=0;a<=1;a++)for(int b=0;b<=1;b++)for(int fx=0;fx<=1;fx++){
        BTT *det=btt_new(256,4,15,512,512,512,12000,214,318);
        if(!det)return 1;
        btt_set_tracking_mode(det,BTT_ONSET_AND_TEMPO_TRACKING);
        double other=0;
        for(int j=0;j<12000*6;j+=32){
            float buf[32];
            for(int n=0;n<32;n++){
                double sum=0;
                for(int k=0;k<4;k++){
                    int pos=(j+n)*4+k;
                    float decks[]={beat(pos,src[0][a]),beat(pos,src[1][b])};
                    sum+=decks[deck];
                    other+=fabs((decks[0]+decks[1])*(fx?sin(pos*.00044):1));
                }
                buf[n]=sum*.25;
            }
            btt_process(det,buf,32);
            if((j+32)%12000==0)printf("%d,%d,%d,%d,%d,%.4f\n",deck,a,b,fx,(j+32)/12000,btt_get_tempo_bpm(det));
        }
        if(other<=0)return 1;
        btt_destroy(det);
    }
    return 0;
}
