CC ?= cc
CFLAGS ?= -O2
PKGS = libmariadb json-c zlib libzstd libcurl libcrypto
CPPFLAGS += -D_GNU_SOURCE $(shell pkg-config --cflags $(PKGS))
LDLIBS += $(shell pkg-config --libs $(PKGS))
SOURCES = main.c events.c rows.c payload.c query.c worker.c transaction.c delivery.c transport.c response.c inbox.c

duavia-cdc-c: $(SOURCES) cdc.h worker.h response.h
	$(CC) $(CPPFLAGS) $(CFLAGS) -std=c11 -Wall -Wextra $(LDFLAGS) -o $@ $(SOURCES) $(LDLIBS)

.PHONY: clean
clean:
	$(RM) duavia-cdc-c
