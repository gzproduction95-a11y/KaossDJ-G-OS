#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <math.h>
#include "BTT.h"
#include "guide.h"
// Inputs are the left-channel samples from the T3.3 short-hold test,
// rounded to signed 16 bit at 12 kHz. Second dataset from hold.c.
static float sample(int type,int tempo,int n){
 double t=n/12000.,d=fmod(t,60./tempo);
 if(!type) return nearbyint(14000*exp(-26*d)*sin(2*M_PI*70*d))/32768.;
 double noise=(int32_t)((uint32_t)n*4u*2654435761u)/2147483648.;
 double k=sin(6.283185*(55*d+2*(1-exp(-60*d))))*.62*exp(-26*d);
 return nearbyint(32000*(k+.15*exp(-fmod(t,30./tempo)*135)*noise))/32768.;
}
static void test(int group,int type,int tempo,int offset,float *data){
 BTT *b=btt_new(256,4,15,512,512,512,12000,214,318);
 if (!b) exit(2);
 btt_set_tracking_mode(b,BTT_ONSET_AND_TEMPO_TRACKING);
 printf("%d,%d,%d,%d",group,type,tempo,offset);
 for(int j=0;j<48000;j+=32){
    float x[32];
    for(int n=0;n<32;n++)x[n]=data[j+n];
    btt_process(b,x,32);
    if((j+32)==36000||(j+32)==48000){double v=btt_get_tempo_bpm(b),g=pulse(data,j+32);printf(",%.6f,%.6f,%.6f",v,g,pick(v,g));}
 }
 puts(""); btt_destroy(b);
}
int main(){
 puts("group,type,bpm,offset,s3,guide3,pick3,s4,guide4,pick4");
 for(int type=0;type<2;type++)for(int k=0;k<10;k++){
   int bpm=((int[]){70,75,80,90,100,115,120,128,140,174})[k];
   float x[60000];
   for(int i=0;i<60000;i++)x[i]=sample(type,bpm,i);
   for(int phase=0;phase<8;phase++) test(0,type,bpm,phase,x+(int)nearbyint(phase/8.*720000/bpm));
 }
#include "hold_vectors.inc"
    test(1,style,bpm,offset,stream);
 }
}
