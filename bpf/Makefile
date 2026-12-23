# LinuxTrace eBPF bind tracer build (run on the lab VM with clang, bpftool, libbpf-dev)
BPFCC ?= clang
HOSTCC ?= gcc
BPF_CFLAGS = -g -O2 -target bpf -I. -I/usr/include/x86_64-linux-gnu -Wall
HOST_CFLAGS = -g -O2 -Wall -Wextra -I.
LIBS = -lbpf -lelf -lz

all: lt-bpf-bind

bind_trace.bpf.o: bind_trace.bpf.c bind_trace.h
	$(BPFCC) $(BPF_CFLAGS) -c bind_trace.bpf.c -o bind_trace.bpf.o

bind_trace.skel.h: bind_trace.bpf.o
	bpftool gen skeleton bind_trace.bpf.o > bind_trace.skel.h

lt-bpf-bind: bind_trace.c bind_trace.skel.h bind_trace.h
	$(HOSTCC) $(HOST_CFLAGS) bind_trace.c -o lt-bpf-bind $(LIBS)

clean:
	rm -f bind_trace.bpf.o bind_trace.skel.h lt-bpf-bind

.PHONY: all clean
