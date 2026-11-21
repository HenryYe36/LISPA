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
EXTRA_CFLAGS = -DLUA_USE_POSIX -DLUA_COMPAT_5_3
EXTRA_LIBS = -lm -ldl

all:
	$(ZCC) $(CCC_OPTS) $(CCC_OPTS_ADD) $(EXTRA_CFLAGS) -c *.c
	$(LDCC) $(LD_OPTS) $(CCC_OPTS_ADD) *.o $(EXTRA_LIBS)

clean:
	rm -f a.out *.o *.a *.s *.i *.I ftmp_out tmp_bat
