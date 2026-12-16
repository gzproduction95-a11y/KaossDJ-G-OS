// Desktop-only hold duration study. BTT c039090. No audio engine or device code.
#include <stdio.h>
#include <math.h>
#include <time.h>
#include <stdint.h>
#include <stdlib.h>
#include "BTT.h"

int main(void){
    puts("mode,bpm,pattern,offset_ms,t2,t3,t4,t5,t6,t8,cpu_ms");
    for (int style=0;style<3;style++) for(int off=0;off<3;off++) for(int k=0;k<8;k++){
        int bpm=((int[]){70,90,100,115,120,128,140,174})[k];
        int offset=((int[]){0,113,281})[off];
        float stream[96000];
        uint32_t seed=1;
        for(int i=0;i<96000;i++){
            double beat=60./bpm,t=i/12000.+offset/1000.;
            int step=(int)floor(4*t/beat+1e-9),p=step%16;
            double dt=t-step*beat/4;
            seed=1664525U*seed+1013904223U;
            double noise=(int32_t)seed/2147483648.;
            int kick=style==0?p%4==0:style==1?(p==0||p==6||p==8||p==11):(p==0||p==8);
            double hat=(p%2==0?.16:.035);
            stream[i]=kick*.58*exp(-26*dt)*sin(6.283185*(57*dt+1.6*(1-exp(-60*dt))))+
                noise*((p%8==4)*.38*exp(-27*dt)+hat*exp(-160*dt))+
                .07*sin(6.283185*83*t)+.01*noise;
        }
        for(int mode=0;mode<2;mode++){
            BTT *b=btt_new(256,4,15,512,512,512,12000,214,318);
            if(!b)return 1;
            if(mode)btt_set_tracking_mode(b,BTT_ONSET_AND_TEMPO_TRACKING);
            printf("%d,%d,%d,%d",mode,bpm,style,offset);
            clock_t start=clock();
            for(int j=0;j<96000;j+=32){
                float x[32];for(int n=0;n<32;n++)x[n]=stream[j+n];
                btt_process(b,x,32);
                if((j+32)%12000==0){
                    int sec=(j+32)/12000;
                    if(sec>=2&&sec!=7)printf(",%.3f",btt_get_tempo_bpm(b));
                }
            }
            printf(",%.3f\n",1000.*(clock()-start)/CLOCKS_PER_SEC);
            btt_destroy(b);
        }
    }
}
