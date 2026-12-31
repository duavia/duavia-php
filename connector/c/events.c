#include "cdc.h"
#include <zlib.h>

enum { MYSQL_TRANSACTION_PAYLOAD = 40 };

static void verify(Slice raw, Slice *body) {
    if (body->left < 4) fail("missing checksum");
    body->left -= 4;
    Slice tail = {body->p + body->left, 4};
    if (number(&tail, 4) != crc32(0, raw.p, (uInt)(raw.left - 4)))
        fail("binlog checksum mismatch");
}

static void description(Stream *stream, Slice data) {
    if (data.left < 62 || number(&data, 2) != 4) fail("unknown binlog format");
    take(&data, 54);
    if (number(&data, 1) != 19) fail("unknown event header");
    uint8_t algorithm = data.p[data.left - 5];
    if (algorithm > 1) fail("unknown checksum algorithm");
    stream->crc = algorithm == 1;
    stream->mapped = false;
}

void event(Stream *stream, Slice raw, const Point *outer) {
    Slice data = raw;
    Point point;
    point.timestamp = number(&data, 4);
    unsigned type = number(&data, 1);
    take(&data, 4);
    if (number(&data, 4) != raw.left) fail("invalid event size");
    point.pos = number(&data, 4);
    take(&data, 2);
    if (outer) {
        if (type == FORMAT_DESCRIPTION_EVENT || type == ROTATE_EVENT || type == MYSQL_TRANSACTION_PAYLOAD)
            fail("invalid nested event");
        point = *outer;
    } else {
        if (type == FORMAT_DESCRIPTION_EVENT) description(stream, data);
        if (stream->crc) verify(raw, &data);
    }
    switch (type) {
    case TABLE_MAP_EVENT:
        table_map(stream, data);
        break;
    case WRITE_ROWS_EVENT_V1:
    case WRITE_ROWS_EVENT:
        insert_rows(stream, data, type == WRITE_ROWS_EVENT);
        break;
    case QUERY_EVENT:
        query(stream, data, point);
        break;
    case XID_EVENT:
        if (data.left != 8) fail("malformed XID");
        commit(stream, point, (Slice){0});
        break;
    case ROTATE_EVENT:
        take(&data, 8);
        filename(stream, data.p, data.left);
        stream->mapped = false;
        break;
    case MYSQL_TRANSACTION_PAYLOAD:
        payload(stream, data, point);
        break;
    case INCIDENT_EVENT:
        fail("replication incident");
    }
}
