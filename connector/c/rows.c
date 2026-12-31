#include "cdc.h"

static bool name_matches(Slice *data, const char *target) {
    unsigned len = number(data, 1);
    const uint8_t *name = take(data, len);
    if (number(data, 1)) fail("malformed table map");
    return len == strlen(target) && !memcmp(name, target, len);
}

static int width(uint8_t type, Slice *metadata) {
    switch (type) {
    case MYSQL_TYPE_VAR_STRING:
    case MYSQL_TYPE_VARCHAR:
        return number(metadata, 2) > 255 ? 2 : 1;
    case MYSQL_TYPE_JSON:
    case MYSQL_TYPE_BLOB: {
        int bytes = number(metadata, 1);
        if (bytes < 1 || bytes > 4) fail("invalid blob width");
        return bytes;
    }
    case MYSQL_TYPE_TIMESTAMP2:
    case MYSQL_TYPE_DATETIME2: {
        int precision = number(metadata, 1);
        if (precision > 6) fail("invalid temporal precision");
        return -(type == MYSQL_TYPE_DATETIME2 ? 5 : 4) - (precision + 1) / 2;
    }
    default:
        fail("unsupported outbox column");
    }
}

void table_map(Stream *stream, Slice data) {
    uint64_t id = number(&data, 6);
    take(&data, 2);
    if (stream->table == id) stream->mapped = false;
    if (!name_matches(&data, stream->database) || !name_matches(&data, "ixl_outbox")) return;
    uint64_t columns = packed(&data);
    if (!columns || columns > sizeof stream->widths / sizeof *stream->widths)
        fail("invalid outbox column count");
    const uint8_t *types = take(&data, columns);
    if (types[0] != MYSQL_TYPE_VARCHAR && types[0] != MYSQL_TYPE_VAR_STRING)
        fail("invalid event identifier column");
    uint64_t length = packed(&data);
    Slice metadata = block(&data, length);
    for (unsigned i = 0; i < columns; ++i)
        stream->widths[i] = width(types[i], &metadata);
    if (metadata.left) fail("unexpected metadata");
    take(&data, (columns + 7) / 8);
    stream->columns = (unsigned)columns;
    stream->mapped = true;
    stream->table = id;
}

static bool bit(const uint8_t *bitmap, unsigned i) {
    return (bitmap[i / 8] & (1u << (i % 8))) != 0;
}

void insert_rows(Stream *stream, Slice data, bool v2) {
    uint64_t table = number(&data, 6);
    unsigned flags = number(&data, 2);
    bool match = stream->mapped && table == stream->table;
    if (flags & 1) stream->mapped = false;
    if (!match) return;
    if (v2) {
        unsigned extra = number(&data, 2);
        if (extra < 2) fail("invalid row header");
        take(&data, extra - 2);
    }
    if (packed(&data) != stream->columns) fail("inconsistent table map");
    const uint8_t *present = take(&data, (stream->columns + 7) / 8);
    if (!bit(present, 0) || !data.left) fail("missing outbox identifier");
    unsigned count = 0;
    for (unsigned i = 0; i < stream->columns; ++i)
        count += bit(present, i);
    while (data.left) {
        const uint8_t *nulls = take(&data, (count + 7) / 8);
        if (bit(nulls, 0)) fail("null outbox identifier");
        unsigned index = 0;
        Slice id = {0};
        for (unsigned i = 0; i < stream->columns; ++i) {
            if (!bit(present, i) || bit(nulls, index++)) continue;
            int width = stream->widths[i];
            uint64_t size = width > 0 ? number(&data, width) : (uint64_t)-width;
            Slice value = block(&data, size);
            if (!i) id = value;
        }
        if (!id.left || memchr(id.p, 0, id.left)) fail("invalid outbox identifier");
        row_id(id);
    }
}
