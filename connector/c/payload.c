#include "cdc.h"
#include <zstd.h>

typedef struct {
    ZSTD_DCtx *codec;
    ZSTD_inBuffer input;
    bool complete;
} Reader;

static size_t read_payload(Reader *r, uint8_t *dst, size_t n) {
    if (!r->codec) {
        size_t available = r->input.size - r->input.pos;
        if (n > available) n = available;
        memcpy(dst, (const uint8_t *)r->input.src + r->input.pos, n);
        r->input.pos += n;
        return n;
    }
    ZSTD_outBuffer out = {dst, n, 0};
    while (out.pos < n && !r->complete) {
        size_t prev_in = r->input.pos, prev_out = out.pos;
        size_t status = ZSTD_decompressStream(r->codec, &out, &r->input);
        if (ZSTD_isError(status)) fail("cannot decompress transaction");
        r->complete = status == 0 && r->input.pos == r->input.size;
        if (!r->complete && prev_in == r->input.pos && prev_out == out.pos)
            fail("incomplete transaction");
    }
    return out.pos;
}

static void unpack(Stream *stream, Reader *reader, Point point, uint64_t expected) {
    uint8_t header[19];
    size_t got = read_payload(reader, header, sizeof header);
    uint64_t total = 0;
    uint8_t *bytes = NULL;
    size_t capacity = 0;
    while (got) {
        if (got != sizeof header) fail("truncated transaction");
        Slice size_field = {header + 9, 4};
        uint32_t size = number(&size_field, 4);
        if (size < sizeof header || size > 1024u * 1024 * 1024)
            fail("invalid nested event size");
        if (capacity < size) {
            bytes = realloc(bytes, size);
            if (!bytes) fail("allocation failed");
            capacity = size;
        }
        memcpy(bytes, header, sizeof header);
        size_t body = size - sizeof header;
        if (read_payload(reader, bytes + sizeof header, body) != body)
            fail("truncated nested event");
        total += size;
        got = read_payload(reader, header, sizeof header);
        if (total > expected || (!got && expected != UINT64_MAX && total != expected))
            fail("transaction length mismatch");
        event(stream, (Slice){bytes, size}, &point);
    }
    if (!total) fail("empty transaction");
    free(bytes);
}

void payload(Stream *stream, Slice data, Point point) {
    uint64_t fields[4] = {0, UINT64_MAX, UINT64_MAX, UINT64_MAX};
    for (;;) {
        uint64_t type = packed(&data);
        if (!type) break;
        uint64_t size = packed(&data);
        Slice field = block(&data, size);
        if (type <= 3) {
            fields[type] = packed(&field);
            if (field.left) fail("invalid transaction header");
        }
    }
    if (fields[1] != data.left || !data.left) fail("invalid payload size");
    Reader reader = {.input = {data.p, data.left, 0}};
    if (fields[2] == 0) {
        reader.codec = ZSTD_createDCtx();
        if (!reader.codec) fail("allocation failed");
    } else if (fields[2] != 255) {
        fail("unknown compression method");
    }
    unpack(stream, &reader, point, fields[3]);
    ZSTD_freeDCtx(reader.codec);
}
