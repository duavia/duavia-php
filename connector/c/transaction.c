#include "worker.h"
#include <time.h>

static Json *pending;
static struct timespec checkpoint;

static struct timespec now(void) {
    struct timespec value;
    if (clock_gettime(CLOCK_MONOTONIC, &value)) fail("monotonic clock unavailable");
    return value;
}

void transaction_start(void) {
    checkpoint = now();
}

static Json *bytes(Slice value) {
    if (value.left > MAX_FRAME) fail("message too large");
    return checked(json_object_new_string_len((const char *)value.p, (int)value.left));
}

void row_id(Slice id) {
    if (!pending) pending = checked(json_object_new_array());
    if (json_object_array_add(pending, bytes(id))) fail("cannot buffer event");
}

void rollback(Stream *stream) {
    stream->mapped = false;
    if (pending) json_object_put(pending);
    pending = NULL;
}

static Json *names(Json *parent, const char *key) {
    Json *array = member(parent, key, json_type_array);
    Json *set = checked(json_object_new_object());
    for (size_t i = 0; i < json_object_array_length(array); ++i)
        field(set, string_value(json_object_array_get_idx(array, i)), NULL);
    return set;
}

static bool contains(Json *set, const char *key) {
    Json *value;
    return json_object_object_get_ex(set, key, &value);
}

static void route(Json *target, Json *fields, Json *allowed_export) {
    Json *read = names(target, "read"), *send = names(target, "send");
    Json *export = allowed_export ? names(target, "export") : NULL;
    Json *intersection = checked(json_object_new_array());
    bool identity = false;
    json_object_object_foreach(fields, key, unused) {
        (void)unused;
        if (!contains(read, key) || !contains(send, key)) continue;
        if (export && (!contains(export, key) || !contains(allowed_export, key))) continue;
        if (!strcmp(key, "id")) identity = true;
        if (json_object_array_add(intersection, text(key))) fail("cannot allocate projection");
    }
    json_object_put(read);
    json_object_put(send);
    if (export) json_object_put(export);
    if (!identity) {
        json_object_put(intersection);
        return;
    }
    Json *request = message("emit");
    field(request, "id", text(setting(target, "id")));
    field(request, "fields", intersection);
    acknowledge(request);
}

static void plan(Json *data) {
    Json *skip;
    if (json_object_object_get_ex(data, "skip", &skip) && flag(data, "skip")) return;
    const char *origin = nullable(data, "origin"), *destination = nullable(data, "destination");
    Json *fields = names(data, "fields"), *targets = member(data, "targets", json_type_array);
    Json *export = !strcmp(setting(data, "operation"), "export") ? names(data, "exportFields") : NULL;
    for (size_t i = 0; i < json_object_array_length(targets); ++i) {
        Json *target = json_object_array_get_idx(targets, i);
        const char *id = setting(target, "id");
        if (origin && !strcmp(origin, id)) continue;
        if (destination && strcmp(destination, id)) continue;
        route(target, fields, export);
    }
    if (export) json_object_put(export);
    json_object_put(fields);
    acknowledge(message("planned"));
}

static Json *position(const char *type, Stream *stream, Point point) {
    Json *object = message(type);
    field(object, "file", text(stream->file));
    field(object, "pos", counter(point.pos));
    return object;
}

void commit(Stream *stream, Point point, Slice ddl) {
    if (point.pos < 4) fail("invalid commit offset");
    stream->mapped = false;
    if (!pending && !ddl.left) {
        struct timespec current = now();
        time_t seconds = current.tv_sec - checkpoint.tv_sec;
        if (seconds < 30 || (seconds == 30 && current.tv_nsec < checkpoint.tv_nsec)) return;
    }
    size_t count = pending ? json_object_array_length(pending) : 0;
    for (size_t i = 0; i < count; ++i) {
        Json *request = position("event", stream, point);
        field(request, "id", json_object_get(json_object_array_get_idx(pending, i)));
        field(request, "row", counter(i));
        Json *data = call(request);
        plan(data);
        json_object_put(data);
    }
    Json *request = position("checkpoint", stream, point);
    field(request, "timestamp", counter(point.timestamp));
    field(request, "ddl", ddl.left ? bytes(ddl) : NULL);
    acknowledge(request);
    checkpoint = now();
    rollback(stream);
}
