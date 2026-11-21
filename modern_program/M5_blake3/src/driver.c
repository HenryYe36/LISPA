/* BLAKE3 (portable) hashing driver for autotuning. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "blake3.h"
#ifndef LOOPS
#define LOOPS 220
#endif
int main(int argc,char**argv){
  if(argc<2){fprintf(stderr,"usage: %s <file>\n",argv[0]);return 1;}
  FILE*f=fopen(argv[1],"rb"); if(!f){perror("open");return 1;}
  fseek(f,0,SEEK_END); size_t n=(size_t)ftell(f); fseek(f,0,SEEK_SET);
  unsigned char*in=malloc(n); if(fread(in,1,n,f)!=n){fprintf(stderr,"read\n");return 1;} fclose(f);
  uint8_t key[BLAKE3_KEY_LEN]={0}; uint8_t out[BLAKE3_OUT_LEN];
  for(int r=0;r<LOOPS;r++){ blake3_hasher h; blake3_hasher_init_keyed(&h,key); blake3_hasher_update(&h,in,n); blake3_hasher_finalize(&h,out,BLAKE3_OUT_LEN); memcpy(key,out,BLAKE3_KEY_LEN); }
  for(int i=0;i<BLAKE3_OUT_LEN;i++)printf("%02x",out[i]); printf("\n"); return 0; }
