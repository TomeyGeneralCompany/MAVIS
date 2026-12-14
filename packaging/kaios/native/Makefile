CC ?= gcc
CFLAGS ?= -O2 -std=c11 -Wall -Wextra -Wno-format-truncation -pthread -D_POSIX_C_SOURCE=200809L -D_DEFAULT_SOURCE
LDFLAGS ?= -pthread -lm

all: mavis-kaiosd

mavis-kaiosd: mavis_kaios_daemon.c
	$(CC) $(CFLAGS) -o $@ $< $(LDFLAGS)

static: mavis_kaios_daemon.c
	$(CC) $(CFLAGS) -static -o mavis-kaiosd $< $(LDFLAGS)

clean:
	rm -f mavis-kaiosd

.PHONY: all static clean
