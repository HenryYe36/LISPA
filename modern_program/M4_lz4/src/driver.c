/* lz4 roundtrip driver for autotuning. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "lz4.h"
#include "lz4hc.h"
#ifndef LOOPS
#define LOOPS 40
#endif
static unsigned long fnv(const unsigned char*p,size_t n){unsigned long h=1469598103934665603UL;for(size_t i=0;i<n;i++){h^=p[i];h*=1099511628211UL;}return h;}
int main(int argc,char**argv){
  if(argc<2){fprintf(stderr,"usage: %s <file>\n",argv[0]);return 1;}
  FILE*f=fopen(argv[1],"rb"); if(!f){perror("open");return 1;}
  fseek(f,0,SEEK_END); int n=(int)ftell(f); fseek(f,0,SEEK_SET);
  char*in=malloc(n); if((int)fread(in,1,n,f)!=n){fprintf(stderr,"read\n");return 1;} fclose(f);
  int cap=LZ4_compressBound(n); char*c=malloc(cap); char*d=malloc(n); unsigned long acc=0; int s1=0,s2=0;
  for(int r=0;r<LOOPS;r++){
    s1=LZ4_compress_default(in,c,n,cap); if(s1<=0)return 2; if(LZ4_decompress_safe(c,d,s1,n)!=n||memcmp(d,in,n))return 3; acc=acc*31+fnv((unsigned char*)c,s1);
    if(r%4==0){ s2=LZ4_compress_HC(in,c,n,cap,9); if(s2<=0)return 4; if(LZ4_decompress_safe(c,d,s2,n)!=n||memcmp(d,in,n))return 5; acc=acc*31+fnv((unsigned char*)c,s2);}
  }
  printf("lz4 n=%d fast=%d hc9=%d chk=%lx\n",n,s1,s2,acc); return 0; }
