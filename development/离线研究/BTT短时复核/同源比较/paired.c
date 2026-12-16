// Reuse the archived signal generators. Both analyzers get identical mono PCM16.
#define test collect
#define main generate
#include "vectors.inc"
#undef main
#undef test
static FILE *audio;
static void collect(int group,int type,int tempo,int offset,float *data){
 int16_t pcm[48000];
 float f[48000];
 for(int i=0;i<48000;i++){
    long v=lrint(data[i]*32768.);
    pcm[i]=v>32767?32767:(v< -32767?-32767:v);
    f[i]=pcm[i]/32768.f;
 }
 if(fwrite(pcm,sizeof(*pcm),48000,audio)!=48000)exit(3);
 BTT *b=btt_new(256,4,15,512,512,512,12000,214,318);
 if(!b)exit(2);
 btt_set_tracking_mode(b,BTT_ONSET_AND_TEMPO_TRACKING);
 printf("%d,%d,%d,%d",group,type,tempo,offset);
 for(int j=0;j<48000;j+=32){
    float x[32];
    for(int n=0;n<32;n++)x[n]=f[j+n];
    btt_process(b,x,32);
    if(j+32>=24000 && (j+32)%12000==0){
       double v=btt_get_tempo_bpm(b),g=pulse(f,j+32);
       printf(",%.10f,%.10f,%.10f",v,g,pick(v,g));
    }
 }
 puts(""); btt_destroy(b);
}
int main(int argc,char **argv){
 if(argc!=3)return 3;
 FILE *song=fopen(argv[1],"rb");
 audio=fopen(argv[2],"wb");
 if(!song||!audio)return 4;
 puts("group,type,bpm,offset,b2,g2,p2,b3,g3,p3,b4,g4,p4");
 generate();
 float x[48000];
 for(int s=10;s<=160;s+=10){
    if(fseek(song,s*12000*sizeof(float),SEEK_SET)||fread(x,sizeof(float),48000,song)!=48000)return 5;
    collect(2,0,90,s,x);
 }
 for(int k=0;k<10;k++){
    int bpm=((int[]){70,75,80,90,100,115,120,128,140,174})[k];
    for(int db=0;db<=30;db+=6){
        for(int i=0;i<48000;i++)x[i]=sample(1,bpm,i)*pow(10.,-db/20.);
        collect(3,db,bpm,0,x);
    }
 }
 for(int k=0;k<5;k++){
    uint32_t seed=20261215;
    for(int i=0;i<48000;i++){
       seed=1664525U*seed+1013904223U;
       x[i]=k==0?0:k==1?.25:k==2?.25*sin(2*M_PI*440*i/12000.):k==3?.22*(int32_t)seed/2147483648.:.5*exp(-i/800.);
    }
    collect(4,k,0,0,x);
 }
 fclose(song);fclose(audio);
}
