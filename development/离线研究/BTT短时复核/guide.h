// Desktop experiment, independent of ground-truth, no tap and no previous tempo.
// Estimate pulse interval from prominent onsets, reject irregular intervals.
// Only use it to disambiguate BTT at nearby tempo ratios.
static double pulse(const float *x,int length){
 float energy[400]={0},peak=0;
 for(int n=0;n<length;n++){
    energy[n/120]+=fabsf(x[n]);
    if(energy[n/120]>peak)peak=energy[n/120];
 }
 if(peak<.12f)return 0;
 int prev=-100,beats[16],count=0;
 for(int i=0;i<length/120;i++){
    if(energy[i]<peak*.33f||i-prev<25)continue;
    if(i>0 && energy[i-1]>=energy[i])continue;
    if(i+1<length/120 && energy[i+1]>energy[i])continue;
    beats[count++]=prev=i;
 }
 if(count<3)return 0;
 double spacing=(beats[count-1]-beats[0])/(count-1.);
 for(int i=1;i<count;i++)
   if(fabs((beats[i]-beats[i-1])-spacing)>spacing*.08)return 0;
 double value=6000./spacing;
 return value>=65 && value<=200 ? value:0;
}
static double pick(double raw,double guide){
 if(guide && raw){
    if(fabs(raw/2-guide)<.04*guide)return raw/2;
    if(fabs(raw*2-guide)<.04*guide)return raw*2;
 }
 return raw;
}
