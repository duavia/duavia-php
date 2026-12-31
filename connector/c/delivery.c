#include "worker.h"
#include <openssl/rand.h>

static int64_t backoff(Json *request, unsigned failures) {
    unsigned initial = integer(request, "retry_seconds", 1, INT_MAX);
    unsigned cap = integer(request, "retry_cap_seconds", 1, INT_MAX);
    int64_t after = json_object_get_int64(member(request, "after", json_type_int));
    if (after < 0) fail("invalid retry delay");
    uint32_t seed;
    if (RAND_bytes((unsigned char *)&seed, sizeof seed) != 1) fail("randomness unavailable");
    double ratio = 0.8 + 0.4 * ((double)seed / UINT32_MAX);
    uint64_t scale = UINT64_C(1) << (failures < 30 ? failures : 30);
    int64_t delay = (int64_t)(initial * scale * ratio + 0.5);
    if (delay > cap) delay = cap;
    return delay > after ? delay : after;
}

void delivery(Json *request) {
    const char *action = setting(request, "action");
    if (!strcmp(action, "http")) {
        transport(request);
        return;
    }
    if (!strcmp(action, "queueRetry")) {
        unsigned failures = integer(request, "failures", 0, UINT_MAX);
        unsigned cap = integer(request, "retry_cap_seconds", 1, INT_MAX);
        uint64_t delay = integer(request, "retry_seconds", 1, INT_MAX);
        delay <<= failures < 30 ? failures : 30;
        if (delay > cap) delay = cap;
        Json *out = checked(json_object_new_object());
        field(out, "delay", counter(delay < 86400 ? delay : 86400));
        emit(out);
        return;
    }
    if (strcmp(action, "finish")) fail("invalid delivery action");
    const char *state = setting(request, "state");
    int64_t delay = integer(request, "lease_seconds", 1, INT_MAX);
    if (!strcmp(state, "retry")) {
        unsigned failures = integer(request, "failures", 0, UINT_MAX);
        unsigned attempts = integer(request, "max_attempts", 1, INT_MAX);
        if (failures >= attempts - 1) state = "failed";
        delay = backoff(request, failures);
    }
    Json *out = checked(json_object_new_object());
    field(out, "state", text(state));
    field(out, "delay", counter(delay));
    emit(out);
}

void dispatch(Json *request) {
    const char *channel = string_value(member(request, "channel", json_type_string));
    if (!strcmp(channel, "network")) fail("network requires local socket");
    bool queued = flag(request, "from_queue"), event = flag(request, "event");
    bool topic = flag(request, "topic"), queue = flag(request, "queue");
    const char *route = "https";
    if (!queued && event) {
        if (!strcmp(channel, "cloudflare")) route = "cloudflare";
        else if (!strcmp(channel, "aws") && (topic || queue)) route = "aws";
    }
    Json *reply = checked(json_object_new_object());
    field(reply, "transport", text(route));
    emit(reply);
    for (;;) {
        Json *command = receive();
        bool done = !strcmp(setting(command, "action"), "finish");
        delivery(command);
        json_object_put(command);
        if (done) return;
    }
}
