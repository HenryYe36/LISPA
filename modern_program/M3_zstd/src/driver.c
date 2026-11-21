/* zstd roundtrip driver for autotuning: compress+decompress a corpus at two levels, verify, checksum. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "zstd.h"
#ifndef LOOPS
#define LOOPS 3
#endif
static unsigned long fnv(const unsigned char*p,size_t n){unsigned long h=1469598103934665603UL;for(size_t i=0;i<n;i++){h^=p[i];h*=1099511628211UL;}return h;}
int main(int argc,char**argv){
  if(argc<2){fprintf(stderr,"usage: %s <file>\n",argv[0]);return 1;}
  FILE*f=fopen(argv[1],"rb"); if(!f){perror("open");return 1;}
  fseek(f,0,SEEK_END); size_t n=(size_t)ftell(f); fseek(f,0,SEEK_SET);
  unsigned char*in=malloc(n); if(fread(in,1,n,f)!=n){fprintf(stderr,"read\n");return 1;} fclose(f);
  size_t cap=ZSTD_compressBound(n); unsigned char*c=malloc(cap); unsigned char*d=malloc(n);
  int levels[2]={3,19}; unsigned long acc=0; size_t csz[2]={0,0};
  for(int r=0;r<LOOPS;r++) for(int li=0;li<2;li++){
    size_t cs=ZSTD_compress(c,cap,in,n,levels[li]); if(ZSTD_isError(cs)){fprintf(stderr,"c err\n");return 2;}
    size_t ds=ZSTD_decompress(d,n,c,cs); if(ZSTD_isError(ds)||ds!=n||memcmp(d,in,n)){fprintf(stderr,"roundtrip mismatch\n");return 3;}
    csz[li]=cs; acc=acc*31+fnv(c,cs);
  }
  printf("zstd n=%zu L3=%zu L19=%zu chk=%lx\n",n,csz[0],csz[1],acc); return 0; }
