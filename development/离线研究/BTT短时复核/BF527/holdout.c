// Independent synthetic stress tests. No changes to the archived comparison set.
#include "tempo.c"
#include <math.h>
static uint32_t seed=41731;
static double rnd(void){
 seed=seed*1664525U+1013904223U;
 return ((double)seed/2147483648.)-1;
}
int main(void){
 int16_t x[48000];I f[1592];
 puts("case,bpm,trial,raw3,raw4,hint3,hint4");
 for(int k=0;k<5;k++)for(int trial=0;trial<24;trial++){
    double bpm=69.25+trial*5.5,period=60./bpm;
    double off=(rnd()+1)*period/2,amp=.24+.17*rnd();
    double freq=55.3+trial*197.5;
    for(int i=0;i<48000;i++){
      double t=i/12000.,z=t+off,d=fmod(z,period),h=fmod(z,period/2);
      double v=amp*sin(6.2831853*(63*d+.6*(1-exp(-80*d))))*exp(-20*d);
      v+=.06*rnd()*exp(-140*h)+.003*rnd();
      if(k==1)v+=.06*sin(6.2831853*110*z)+.05*sin(6.2831853*165*z)+.08*rnd()*exp(-40*fmod(z+period,period*2));
      if(k==2)v=.55*sin(6.2831853*freq*t);
      if(k==3)v=rnd()*(.25+.22*rnd());
      if(k==4)v=t<.6?.28*rnd():0;
      x[i]=(int16_t)lrint(32767*v);
    }
    features(x,f);
    int hint=k<2?(int)round(bpm*(trial&1?97:103)):12000;
    printf("%d,%.2f,%d,%d,%d,%d,%d\n",k,k<2?bpm:0,trial,estimate(f,570,0),estimate(f,770,0),estimate(f,570,hint),estimate(f,770,hint));
 }
}
