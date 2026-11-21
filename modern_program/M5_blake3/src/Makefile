# ************ CCC - passing optimization flags ************ (same contract as cBench Makefile.gcc)
ifeq ($(CCC_OPTS),)
 CCC_OPTS =
endif
ifeq ($(CCC_OPTS_ADD),)
 CCC_OPTS_ADD =
endif
ifeq ($(ZCC),)
 ZCC = gcc
endif
ifeq ($(LDCC),)
 LDCC = gcc
endif
ifeq ($(LD_OPTS),)
 LD_OPTS = -o a.out
endif
EXTRA_CFLAGS = -DBLAKE3_NO_SSE2 -DBLAKE3_NO_SSE41 -DBLAKE3_NO_AVX2 -DBLAKE3_NO_AVX512 -DBLAKE3_USE_NEON=0
EXTRA_LIBS = 

all:
	$(ZCC) $(CCC_OPTS) $(CCC_OPTS_ADD) $(EXTRA_CFLAGS) -c *.c
	$(LDCC) $(LD_OPTS) $(CCC_OPTS_ADD) *.o $(EXTRA_LIBS)

clean:
	rm -f a.out *.o *.a *.s *.i *.I ftmp_out tmp_bat
