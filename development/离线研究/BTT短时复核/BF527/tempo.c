// Fixed-point tempo-only adaptation of BTT.c (see LICENSE.BTT).
// Input 12 kHz signed PCM. No floating point, allocation or target division in FFT.
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include "tables.h"
typedef int32_t I;
static I positive(I x){return x>0?x:0;}
static I min(I a,I b){return a<b?a:b;}
static I max(I a,I b){return a>b?a:b;}
static void spectrum(const int16_t *p,I *prev,I *out){
 I z[512];
 for(int i=0;i<256;i++){
  int j=rev[i]>>2;
  z[j]=(p[i]*win[i])>>15;z[j+1]=0;
 }
 for(int n=1;n<=128;n*=2)for(int i=0;i<256;i+=2*n)for(int j=0;j<n;j++){
    int a=2*(i+j),b=a+2*n,w=j*(256/n);
    int x=z[b],y=z[b+1],c=tw[w],s=tw[w+1];
    int u=(c*x+s*y)>>15,v=(c*y-s*x)>>15;
    z[b]=(z[a]-u)>>1;z[b+1]=(z[a+1]-v)>>1;
    z[a]=(z[a]+u)>>1;z[a+1]=(z[a+1]+v)>>1;
 }
 int lo=0,hi=0;
 for(int j=1;j<128;j++){
    int x=abs(z[2*j]),y=abs(z[2*j+1]);
    int mag=max(x,y)+(min(x,y)>>1);
    int inc=positive(mag-prev[j]);prev[j]=mag; if(inc<(mag>>2))inc=0;
    if(j<=4)lo+=inc;else hi+=inc;
 }
 out[0]=lo;out[1]=hi;
}
static void features(const int16_t *x,I *out){
 I prev[128]={0};
 for(int t=0;t<796;t++)spectrum(x+t*60,prev,out+2*t);
}
#ifdef FEATURES
int main(void){
 int16_t x[48000]; I out[1592];
 while(fread(x,sizeof(x),1,stdin)==1){features(x,out);if(!fwrite(out,sizeof(out),1,stdout))return 2;}
 return ferror(stdin);
}
#endif
// Two-band onset strength and linear positive-lag autocorrelation.
// k = 1, 2, 4 harmonic reinforcement as in btt_tempo_tracking.
static I estimate(const I *in,int n,int tap){
 I ac[742]={0},env[796]={0},peak=0;
 for(int i=1;i<n;i++){
    I v=(in[2*i]*3+in[2*i+1])>>3;
    env[i]=min(2047,v);peak=max(peak,env[i]);
 }
 int tail=0;for(int i=n-200;i<n;i++)tail=max(tail,env[i]);
 if(peak<20 || tail*4<peak)return 0;
 I sum=0;
 for(int i=1;i<n;i++)sum+=env[i];
 I floor=sum/n; if(peak<floor*4)return 0;
 for(int i=1;i<n;i++)env[i]=positive(env[i]-floor);
 for(int lag=0;lag<=740;lag++){
    int x=0;
    for(int i=lag;i<n;i++)x+=env[i]*env[i-lag];
    ac[lag]=x>>6;
 }
 int best=0,bv=0;
 for(int t=60;t<=176;t++){
    int v=0;
    for(int h=1;h<=4;h*=2){
       int k=t*h;
       
       int p=ac[k-1]+2*ac[k]+ac[k+1];
       v+=p/h;
    }
    if(tap && abs(tap*t-1200000)<108000)v*=2;
    else if(!tap) v+=(v>>8)*min(48,min((t-60)*3,(176-t)*2));
    if(v>bv){bv=v;best=t;}
 }
 if(!best||bv<ac[0] || !ac[0])return 0;
 
 // Refine the lag using sub-frame location at the longest corroborating interval.
 int num=0,den=0;
 for(int h=1;h<=4;h*=2){
   int p=best*h;
   
   for(int i=best*h-h;i<=best*h+h;i++)if(ac[i]>ac[p])p=i;
   if(ac[p]*10<ac[0])continue;
   int m=2*ac[p]-ac[p-1]-ac[p+1];
   int d=m>0?(ac[p+1]-ac[p-1])*32/m:0;
   if(abs(d)>32)continue;
   num+=(p*64+d)*h;den+=h*h;
 }
 
 return den?(1200000*64*den+num/2)/num:0;
}
#ifdef SCORE
int main(void){
 I f[1592],tap=0;
 while(fread(f,sizeof(f),1,stdin)==1){
   if(fread(&tap,4,1,stdin)!=1)return 2;
   printf("%d %d %d %d %d %d\n",estimate(f,570,0),estimate(f,770,0),
          estimate(f,570,tap*97),estimate(f,770,tap*97),
          estimate(f,570,tap*103),estimate(f,770,tap*103));
 }
 return ferror(stdin);
}
#endif
