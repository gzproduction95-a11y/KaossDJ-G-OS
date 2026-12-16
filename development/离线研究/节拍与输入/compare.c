// Desktop-only 48 kHz synthetic percussion. Count explicit library allocation requests.
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <stdint.h>
#include <string.h>
#include "BTT.h"
#include "aubio.h"
static size_t bytes;
void *count_malloc(size_t n){bytes+=n;return malloc(n);}
void *count_calloc(size_t n,size_t s){bytes+=n*s;return calloc(n,s);}
static uint32_t seed;
static float sample(int n, int bpm, int style){
    double t = n / 48000., beat = 60./bpm;
    int step = (int)floor(t*4/beat+1e-9);
    double dt = t-step*beat/4;
    seed = 1664525U*seed+1013904223U;
    double noise = (int32_t)seed/2147483648.;
    if (style==2 && t>=5 && t<9) return 0;
    int k = step%16;
    int kick = style==1 ? (k==0||k==6||k==8||k==11) : k%4==0;
    return (float)(kick*.65*exp(-dt*26)*sin(6.283185*(55*dt+2*(1-exp(-60*dt))))+
        (k%8==4)*.45*noise*exp(-dt*29)+(k%2==0)*.18*noise*exp(-dt*160));
}
int main(int argc, char **argv){
    static float music[12*48000];
    if(argc==2){
        FILE *f=fopen(argv[1],"rb");
        if(!f || fread(music,sizeof(float),12*48000,f)!=12*48000)return 2;
        fclose(f);
    }
    puts("engine,pattern,bpm,t2,t4,t8,t12,init_requested,run_requested,cpu_ms");
    for(int alg=0;alg<7;alg++)for(int style=argc==2?3:0;style<(argc==2?4:3);style++)for(int i=argc==2?1:0;i<(argc==2?2:6);i++){
        int bpm=((int[]){70,90,120,128,140,174})[i];
        int isb=alg==0||alg==3||alg>=5;
        int hop=alg==0?128:alg==6?512:alg>=3?256:512;
        float x[512]; seed=1;
        bytes=0;
        BTT *b=!isb?NULL:alg==6?btt_new(256,2,15,256,256,256,12000,214,318):alg==5?btt_new(256,4,15,512,512,512,12000,214,318):alg==3?btt_new(1024,4,15,512,512,512,48000,857,1270):btt_new(1024,8,15,1024,1024,1024,48000,857,1270);
        aubio_tempo_t *a=isb?NULL:new_aubio_tempo(alg==2?"specflux":"default",1024,hop,48000);
        fvec_t *out=isb?NULL:new_fvec(2);
        if((isb&&!b)||(!isb&&(!a||!out)))return 1;
        size_t init=bytes;
        clock_t start=clock();
        printf("%s,%d,%d",((const char*[]){"BTT","aubio","aubio_flux","BTT_256","aubio_256","BTT_12k","BTT_12k_small"})[alg],style,bpm);
        for(int n=0;n+hop<=12*48000;n+=hop){
            for(int j=0;j<hop;j++)x[j]=style==3?music[n+j]:sample(n+j,bpm,style);
            if(alg>=5){
                for(int j=0;j<hop/4;j++)x[j]=.25f*(x[4*j]+x[4*j+1]+x[4*j+2]+x[4*j+3]);
            }
            if(!isb){fvec_t in={hop,x}; aubio_tempo_do(a,&in,out);}
            else btt_process(b,x,alg>=5?hop/4:hop);
            int s=(n+hop+hop-1)/48000;
            if((s==2||s==4||s==8||s==12) && n+hop<=s*48000)
                printf(",%.3f",!isb?aubio_tempo_get_bpm(a):btt_get_tempo_bpm(b));
        }
        printf(",%zu,%zu,%.2f\n",init,bytes-init,1000.*(clock()-start)/CLOCKS_PER_SEC);
        if(!isb){del_aubio_tempo(a);del_fvec(out);}else btt_destroy(b);
    }
}
