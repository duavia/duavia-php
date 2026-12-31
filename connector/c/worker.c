#include "worker.h"

Json *checked(Json *object) {
    if (!object) fail("allocation failed");
    return object;
}

Json *member(Json *object, const char *key, enum json_type type) {
    Json *value = NULL;
    if (!json_object_is_type(object, json_type_object) || !json_object_object_get_ex(object, key, &value)
        || !json_object_is_type(value, type))
        fail("invalid connector field");
    return value;
}

const char *string_value(Json *value) {
    if (!json_object_is_type(value, json_type_string)) fail("invalid string");
    const char *raw = json_object_get_string(value);
    if (!raw || strlen(raw) != (size_t)json_object_get_string_len(value)) fail("invalid string");
    return raw;
}

const char *setting(Json *cfg, const char *key) {
    const char *value = string_value(member(cfg, key, json_type_string));
    if (!*value && strcmp(key, "ca")) fail("empty string setting");
    return value;
}

const char *nullable(Json *object, const char *key) {
    Json *value = NULL;
    if (!json_object_object_get_ex(object, key, &value)) fail("missing connector field");
    return value ? string_value(value) : NULL;
}

unsigned integer(Json *cfg, const char *key, unsigned minimum, unsigned maximum) {
    int64_t value = json_object_get_int64(member(cfg, key, json_type_int));
    if (value < minimum || value > maximum) fail("invalid integer setting");
    return (unsigned)value;
}

bool flag(Json *object, const char *key) {
    return json_object_get_boolean(member(object, key, json_type_boolean));
}

void field(Json *object, const char *key, Json *value) {
    if (json_object_object_add(object, key, value)) fail("cannot encode message");
}

Json *message(const char *type) {
    Json *object = checked(json_object_new_object());
    field(object, "type", text(type));
    return object;
}

Json *receive(void) {
    size_t size = 0, capacity = 8192;
    char *frame = malloc(capacity);
    if (!frame) fail("allocation failed");
    for (;;) {
        if (size + 1 == capacity) {
            if (capacity > MAX_FRAME) fail("message too large");
            capacity = capacity == MAX_FRAME ? MAX_FRAME + 2 : capacity * 2;
            frame = realloc(frame, capacity);
            if (!frame) fail("allocation failed");
        }
        if (!fgets(frame + size, (int)(capacity - size), stdin)) fail("connector input closed");
        size_t used = strlen(frame + size);
        if (!used) fail("empty connector message");
        size += used;
        if (frame[size - 1] == '\n') break;
    }
    struct json_tokener *parser = json_tokener_new_ex(64);
    if (!parser) fail("allocation failed");
    json_tokener_set_flags(parser, JSON_TOKENER_STRICT | JSON_TOKENER_VALIDATE_UTF8);
    Json *object = json_tokener_parse_ex(parser, frame, (int)size);
    if (json_tokener_get_error(parser) != json_tokener_success || !json_object_is_type(object, json_type_object))
        fail("invalid connector message");
    json_tokener_free(parser);
    free(frame);
    return object;
}

void emit(Json *object) {
    const char *line = json_object_to_json_string_ext(object, JSON_C_TO_STRING_PLAIN | JSON_C_TO_STRING_NOSLASHESCAPE);
    if (!line || strlen(line) > MAX_FRAME || puts(line) == EOF || fflush(stdout)) fail("output interrupted");
    json_object_put(object);
}

Json *call(Json *request) {
    emit(request);
    return receive();
}

void acknowledge(Json *request) {
    Json *response = call(request);
    if (!flag(response, "ok")) fail("connector request rejected");
    json_object_put(response);
}
