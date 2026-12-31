#ifndef DUAVIA_CDC_H
#define DUAVIA_CDC_H

#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <mysql.h>
#include <mariadb_rpl.h>

typedef struct {
    const uint8_t *p;
    size_t left;
} Slice;

typedef struct {
    uint32_t pos, timestamp;
} Point;

typedef struct {
    char database[257], file[513];
    bool crc, mapped;
    uint64_t table;
    unsigned columns;
    int widths[64];
} Stream;

_Noreturn void fail(const char *error);

static inline const uint8_t *take(Slice *s, size_t n) {
    if (n > s->left) fail("truncated event");
    const uint8_t *p = s->p;
    s->p += n;
    s->left -= n;
    return p;
}

static inline uint64_t number(Slice *s, unsigned bytes) {
    if (bytes > 8) fail("invalid integer");
    const uint8_t *p = take(s, bytes);
    uint64_t result = 0;
    for (unsigned i = 0; i < bytes; ++i)
        result |= (uint64_t)p[i] << (8 * i);
    return result;
}

static inline uint64_t packed(Slice *s) {
    unsigned code = number(s, 1);
    if (code < 251) return code;
    if (code == 252) return number(s, 2);
    if (code == 253) return number(s, 3);
    if (code == 254) return number(s, 8);
    fail("invalid length encoding");
}

static inline Slice block(Slice *s, uint64_t len) {
    if (len > s->left) fail("invalid block size");
    return (Slice){take(s, (size_t)len), (size_t)len};
}

static inline void filename(Stream *stream, const uint8_t *name, size_t len) {
    if (!len || len >= sizeof stream->file || memchr(name, 0, len))
        fail("invalid binlog filename");
    memcpy(stream->file, name, len);
    stream->file[len] = '\0';
}

void event(Stream *stream, Slice raw, const Point *outer);
void payload(Stream *stream, Slice data, Point point);
void table_map(Stream *stream, Slice data);
void insert_rows(Stream *stream, Slice data, bool v2);
void row_id(Slice id);
void query(Stream *stream, Slice data, Point point);
void rollback(Stream *stream);
void commit(Stream *stream, Point point, Slice ddl);

#endif
