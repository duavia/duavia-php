#ifndef DUAVIA_WORKER_H
#define DUAVIA_WORKER_H

#include "cdc.h"
#include <json-c/json.h>
#include <limits.h>

#define MAX_FRAME (64U * 1024U * 1024U)
typedef struct json_object Json;

Json *checked(Json *object);
Json *member(Json *object, const char *key, enum json_type type);
Json *message(const char *type);
Json *receive(void);
Json *call(Json *request);
void acknowledge(Json *request);
void emit(Json *object);
void field(Json *object, const char *key, Json *value);
const char *string_value(Json *value);
const char *setting(Json *cfg, const char *key);
const char *nullable(Json *object, const char *key);
unsigned integer(Json *cfg, const char *key, unsigned minimum, unsigned maximum);
bool flag(Json *object, const char *key);
void delivery(Json *request);
void dispatch(Json *request);
void inbox(Json *request);
void transport(Json *request);
void transaction_start(void);

static inline Json *text(const char *value) {
    return checked(json_object_new_string(value));
}

static inline Json *counter(int64_t value) {
    return checked(json_object_new_int64(value));
}

#endif
