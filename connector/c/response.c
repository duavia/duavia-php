#include "response.h"
#include <ctype.h>
#include <time.h>
#include <openssl/evp.h>

#define MAX_BODY (45U * 1024U * 1024U)
#define MAX_HEADERS (256U * 1024U)

static size_t limit(Response *result) {
    result->too_large = true;
    return 0;
}

size_t body_data(char *data, size_t width, size_t n, void *receiver) {
    Response *response = receiver;
    size_t size = width * n;
    if (!response->maximum) {
        response->discarded = true;
        return 0;
    }
    size_t needed = response->length + size;
    if (needed > response->maximum || needed > MAX_BODY) return limit(response);
    if (needed > response->capacity) {
        size_t capacity = response->capacity ? response->capacity : 16384;
        while (capacity < needed) capacity *= 2;
        if (capacity > response->maximum) capacity = response->maximum;
        response->body = realloc(response->body, capacity);
        if (!response->body) fail("allocation failed");
        response->capacity = capacity;
    }
    if (size) memcpy(response->body + response->length, data, size);
    response->length = needed;
    return size;
}

static char *header_value(const char *begin, const char *end) {
    while (begin < end && (*begin == ' ' || *begin == '\t')) ++begin;
    while (end > begin && strchr(" \r\n\t", end[-1])) --end;
    char *result = malloc(2 * (size_t)(end - begin) + 1);
    if (!result) fail("allocation failed");
    char *dest = result;
    while (begin < end) {
        unsigned char ch = *begin++;
        if (ch >= 128) {
            *dest++ = (char)(192 | (ch >> 6));
            ch = 128 | (ch & 63);
        }
        *dest++ = (char)ch;
    }
    *dest = 0;
    return result;
}

size_t header_data(char *line, size_t width, size_t n, void *receiver) {
    Response *response = receiver;
    size_t size = width * n;
    response->metadata += size;
    if (response->metadata > MAX_HEADERS) return limit(response);
    if (memchr(line, 0, size)) return 0;
    if (size >= 5 && !memcmp(line, "HTTP/", 5)) {
        json_object_put(response->headers);
        json_object_put(response->cookies);
        response->headers = checked(json_object_new_object());
        response->cookies = checked(json_object_new_array());
        return size;
    }
    const char *colon = memchr(line, ':', size);
    if (!colon || colon == line) return size;
    char *key = strndup(line, (size_t)(colon - line));
    if (!key) fail("allocation failed");
    for (char *p = key; *p; ++p) {
        if ((unsigned char)*p > 126 || *p <= 32) {
            free(key);
            return 0;
        }
        *p = (char)tolower((unsigned char)*p);
    }
    char *value = header_value(colon + 1, line + size);
    if (!strcmp(key, "set-cookie")) {
        if (json_object_array_add(response->cookies, text(value))) fail("cannot encode cookie");
    } else {
        Json *old = json_object_object_get(response->headers, key);
        if (old) {
            char *joined;
            if (asprintf(&joined, "%s, %s", string_value(old), value) < 0) fail("allocation failed");
            free(value);
            value = joined;
        }
        field(response->headers, key, text(value));
    }
    free(value);
    free(key);
    return size;
}

static int64_t retry_after(Json *headers) {
    Json *retry = json_object_object_get(headers, "retry-after");
    if (!retry) return 0;
    const char *value = string_value(retry);
    size_t length = strlen(value);
    if (!length) return 0;
    if (strspn(value, "0123456789") == length)
        return length <= 10 ? strtoll(value, NULL, 10) : 0;
    time_t when = curl_getdate(value, NULL), now = time(NULL);
    return when > now ? (int64_t)(when - now) : 0;
}

static const char *transport_error(CURLcode code) {
    switch (code) {
        case CURLE_OK: return "";
        case CURLE_SSL_CONNECT_ERROR:
        case CURLE_PEER_FAILED_VERIFICATION:
        case CURLE_SSL_CERTPROBLEM:
        case CURLE_SSL_CACERT_BADFILE:
        case CURLE_SSL_CIPHER:
        case CURLE_SSL_ISSUER_ERROR:
        case CURLE_SSL_CRL_BADFILE:
        case CURLE_SSL_INVALIDCERTSTATUS: return "tls";
        default: return "network";
    }
}

void complete_response(Response *response, long status, CURLcode code) {
    Json *reply = checked(json_object_new_object());
    if (response->discarded && code == CURLE_WRITE_ERROR && status >= 100) code = CURLE_OK;
    const char *error = response->too_large ? "too-large" : transport_error(code);
    if (code != CURLE_OK && !response->too_large) status = 0;
    field(reply, "status", counter(status));
    field(reply, "after", counter(retry_after(response->headers)));
    field(reply, "headers", response->headers);
    field(reply, "cookies", response->cookies);
    field(reply, "error", text(error));
    if (response->length && !*error) {
        size_t bytes = 4 * ((response->length + 2) / 3);
        unsigned char *encoded = malloc(bytes + 1);
        if (!encoded) fail("allocation failed");
        int length = EVP_EncodeBlock(encoded, response->body, (int)response->length);
        if (length < 0 || (size_t)length != bytes) fail("response encoding failed");
        field(reply, "body", checked(json_object_new_string_len((char *)encoded, length)));
        free(encoded);
    } else field(reply, "body", text(""));
    free(response->body);
    emit(reply);
}
