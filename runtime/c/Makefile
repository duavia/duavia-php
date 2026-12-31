CC ?= cc
PACKAGES := libmariadb json-c libcurl libcrypto libarchive libxml-2.0 libpcre2-8 libpq odbc sqlite3 gmp
CPPFLAGS += -D_GNU_SOURCE $(shell pkg-config --cflags $(PACKAGES))
CFLAGS ?= -O2
CFLAGS += -std=gnu11 -Wall -Wextra -Wformat=2 -MMD -MP
LDLIBS += $(shell pkg-config --libs $(PACKAGES)) -lz -lm -pthread
OBJECTS := $(patsubst %.c,%.o,$(wildcard *.c))
RECOVERY := $(patsubst %.c,%.o,$(wildcard recovery/*.c))
PACK := standards/pack.o standards/xml.o
COMMON := arena.o files.o vault.o

all: duavia-service duavia-recovery duavia-standards

duavia-service: $(OBJECTS)
	$(CC) $(LDFLAGS) $^ $(LDLIBS) -o $@

duavia-recovery: $(RECOVERY) $(COMMON) database.o mysql_compat.o mysql_state.o worker_wake.o worker_source_db.o worker_odbc.o worker_check.o
	$(CC) $(LDFLAGS) $^ $(LDLIBS) -o $@

duavia-standards: $(PACK) $(COMMON)
	$(CC) $(LDFLAGS) $^ $(LDLIBS) -o $@

clean:
	rm -f *.o *.d standards/*.o standards/*.d recovery/*.o recovery/*.d duavia-service duavia-recovery duavia-standards

-include $(OBJECTS:.o=.d) $(RECOVERY:.o=.d) $(PACK:.o=.d)
.PHONY: all clean
