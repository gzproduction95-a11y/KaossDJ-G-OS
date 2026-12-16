#include <time.h>
#include <portaudio.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <signal.h>
#include <unistd.h>
static volatile sig_atomic_t halt=0;
static void quit(int s){halt=1;}
static float *capture;
static unsigned pos=0,capacity;
static int glitches=0, silent=0;
static int process(const void *in,void *out,unsigned long n,const PaStreamCallbackTimeInfo*t,PaStreamCallbackFlags flags,void*data){
 const float *a=in;float *b=out;
 if(flags) glitches++;
 for(int i=0;i<n;i++){
  double ph=2*M_PI*(pos%128)/128;
  float f=silent?0:0.004*(sin(ph)+sin(4*ph)+sin(16*ph));
  if(pos<2400) f*=pos/2400.;
  if(pos>=capacity-2400)f*=pos>=capacity?0:(capacity-pos)/2400.;
  if(pos<capacity && a) {capture[2*pos]=a[2*i];capture[2*pos+1]=a[2*i+1];}
  *b++=f;*b++=f;*b++=0;*b++=0;pos++;
 }
 return pos>=capacity?paComplete:paContinue;
}
int main(int argc,char**argv){
 PaStream*s;int id=-1;PaError err;
 if(Pa_Initialize()!=paNoError)return 1;
 for(int i=0;i<Pa_GetDeviceCount();i++){
  const PaDeviceInfo*d=Pa_GetDeviceInfo(i);
  if(strstr(d->name,"KAOSS DJ")){printf("%s,%d/%d %.0f\n",d->name,d->maxInputChannels,d->maxOutputChannels,d->defaultSampleRate);
   if(d->maxInputChannels==2 && d->maxOutputChannels==4 && d->defaultSampleRate==48000){if(id>=0)return 3;id=i;}}
 }
 fflush(stdout);
 if(argc!=4||id<0){Pa_Terminate();return id<0?2:0;}
 int seconds=atoi(argv[1]); if(seconds<1||seconds>120)return 4;
 silent=atoi(argv[3]);capacity=seconds*48000;capture=calloc(capacity*2,sizeof(float));if(!capture)return 5;
 signal(SIGTERM,quit);signal(SIGINT,quit);
 PaStreamParameters ip={id,2,paFloat32,.025,NULL},op={id,4,paFloat32,.025,NULL};
 err=Pa_OpenStream(&s,&ip,&op,48000,0,paNoFlag,process,NULL);
 if(err){puts(Pa_GetErrorText(err));return 6;}
 err=Pa_StartStream(s);if(err){puts(Pa_GetErrorText(err));return 7;}
 printf("START %ld\n",(long)time(NULL));fflush(stdout);
 while(!halt&&Pa_IsStreamActive(s)>0)Pa_Sleep(100);
 Pa_StopStream(s);Pa_CloseStream(s);Pa_Terminate();
 printf("frames %u flags %d\n",pos,glitches);
 FILE*fp=fopen(argv[2],"wb"); if(!fp)return 8;
 if(pos>capacity)pos=capacity;
 for(int j=0;j<pos/4800;j++){
   double p=0,w[3]={0};
   for(int k=0;k<4800;k++){
    double x=capture[2*(j*4800+k)];p+=x*x;}
   for(int ch=0;ch<3;ch++){
    double c=0,d=0;
    for(int k=0;k<4608;k++){double x=capture[2*(j*4800+k)],ph=2*M_PI*(k%128)*(1<<(2*ch))/128;c+=x*cos(ph);d+=x*sin(ph);}
    w[ch]=20*log10(hypot(c,d)/2304+1e-10);
   }
   fprintf(fp,"%.1f %.2f %.2f %.2f %.2f\n",j/10.,10*log10(p/4800+1e-20),w[0],w[1],w[2]);
 }
 fclose(fp);free(capture);
}
