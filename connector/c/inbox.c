#include "worker.h"

static Json *operation(const char *type) {
    Json *reply = call(message(type));
    const char *status = setting(reply, "status");
    if (strcmp(status, "ok") && strcmp(status, "retry") && strcmp(status, "conflict") &&
        strcmp(status, "rejected") && (strcmp(type, "write") || strcmp(status, "deferred")))
        fail("invalid inbox status");
    return reply;
}

void inbox(Json *request) {
    (void)request;
    for (unsigned i = 0; i < 50; ++i) {
        Json *task = call(message("reserve"));
        if (!flag(task, "task")) {
            json_object_put(task);
            return;
        }
        unsigned attempt = integer(task, "attempt", 1, UINT_MAX);
        json_object_put(task);
        Json *reply = operation("authorize");
        if (!strcmp(setting(reply, "status"), "ok")) {
            json_object_put(reply);
            reply = operation("write");
        }
        const char *status = setting(reply, "status");
        unsigned delay = 0;
        if (!strcmp(status, "ok")) status = "applied";
        if (!strcmp(status, "retry")) {
            if (attempt >= 8) status = "rejected";
            else delay = 5U << (attempt - 1);
        }
        Json *finish = message("finish");
        field(finish, "status", text(status));
        field(finish, "delay", counter(delay));
        json_object_put(reply);
        acknowledge(finish);
    }
}
