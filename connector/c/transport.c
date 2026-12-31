#include "response.h"
#include <arpa/inet.h>
#include <ctype.h>
#include <openssl/evp.h>
#include <strings.h>

static struct curl_slist *append(struct curl_slist *list, const char *entry) {
    struct curl_slist *head = curl_slist_append(list, entry);
    if (!head) fail("allocation failed");
    return head;
}

static struct curl_slist *pinned(const char *address) {
    unsigned char binary[16];
    bool ipv6 = inet_pton(AF_INET6, address, binary) == 1;
    if (!ipv6 && inet_pton(AF_INET, address, binary) != 1) return NULL;
    char entry[INET6_ADDRSTRLEN + 8];
    int written = snprintf(entry, sizeof entry, ipv6 ? "::[%s]:" : "::%s:", address);
    if (written <= 0 || (size_t)written >= sizeof entry) return NULL;
    return append(NULL, entry);
}

static bool token(const char *name) {
    if (!*name) return false;
    for (; *name; ++name)
        if (!isalnum((unsigned char)*name) && !strchr("!#$%&'*+-.^_`|~", *name)) return false;
    return true;
}

static struct curl_slist *outbound(Json *headers) {
    struct curl_slist *list = NULL;
    bool expect = false, content = false, accept = false;
    json_object_object_foreach(headers, name, item) {
        const char *value = string_value(item);
        if (!token(name) || strpbrk(value, "\r\n")) fail("invalid HTTP header");
        if (!strcasecmp(name, "expect")) expect = true;
        if (!strcasecmp(name, "content-type")) content = true;
        if (!strcasecmp(name, "accept")) accept = true;
        char *entry;
        if (asprintf(&entry, "%s%s%s", name, *value ? ": " : ";", value) < 0) fail("allocation failed");
        list = append(list, entry);
        free(entry);
    }
    if (!expect) list = append(list, "Expect:");
    if (!content) list = append(list, "Content-Type:");
    if (!accept) list = append(list, "Accept:");
    return list;
}

static unsigned char *body_bytes(Json *request, long *length) {
    const char *base64 = string_value(member(request, "body", json_type_string));
    size_t size = strlen(base64);
    *length = 0;
    if (!size) return NULL;
    if (size % 4) fail("invalid HTTP body");
    size_t padding = (base64[size - 1] == '=') + (base64[size - 2] == '=');
    if (memchr(base64, '=', size - padding)) fail("invalid HTTP padding");
    unsigned char *body = malloc(size / 4 * 3);
    if (!body) fail("allocation failed");
    int n = EVP_DecodeBlock(body, (const unsigned char *)base64, (int)size);
    if (n != (int)(size / 4 * 3)) fail("invalid HTTP body");
    *length = n - (long)padding;
    return body;
}

static long milliseconds(Json *request, const char *key) {
    Json *value = json_object_object_get(request, key);
    if (!json_object_is_type(value, json_type_int) && !json_object_is_type(value, json_type_double))
        fail("missing HTTP timeout");
    double ms = json_object_get_double(value) * 1000.;
    if (!(ms > 0 && ms <= INT_MAX)) fail("invalid HTTP timeout");
    return ms < 1 ? 1 : (long)ms;
}

static bool valid_url(const char *url) {
    if (strncasecmp(url, "https://", 8) || strchr(url, '#') || strchr(url, '\\')) return false;
    const char *authority = url + 8;
    size_t length = strcspn(authority, "/?");
    return length && !memchr(authority, '@', length);
}

#define SET(key, value) do { if (curl_easy_setopt(curl, key, value) != CURLE_OK) fail("HTTP option unavailable"); } while (0)

void transport(Json *request) {
    if (curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) fail("HTTP initialization failed");
    CURL *curl = curl_easy_init();
    if (!curl) fail("HTTP initialization failed");
    const char *url = setting(request, "url"), *method = setting(request, "method");
    struct curl_slist *target = pinned(setting(request, "address"));
    struct curl_slist *headers = outbound(member(request, "headers", json_type_object));
    Response response = {.maximum = integer(request, "maximum", 0, UINT_MAX),
                         .headers = checked(json_object_new_object()), .cookies = checked(json_object_new_array())};
    long length = 0, status = 0;
    unsigned char *body = body_bytes(request, &length);
    CURLcode code = CURLE_URL_MALFORMAT;
    if (target && valid_url(url) && token(method)) {
        SET(CURLOPT_URL, url);
        SET(CURLOPT_CONNECT_TO, target);
        SET(CURLOPT_PROXY, "");
        SET(CURLOPT_FOLLOWLOCATION, 0L);
        SET(CURLOPT_HTTP_CONTENT_DECODING, 0L);
        SET(CURLOPT_SSL_VERIFYPEER, 1L);
        SET(CURLOPT_SSL_VERIFYHOST, 2L);
        SET(CURLOPT_SSLVERSION, (long)CURL_SSLVERSION_TLSv1_2);
        SET(CURLOPT_HTTP_VERSION, (long)CURL_HTTP_VERSION_1_1);
        SET(CURLOPT_PATH_AS_IS, 1L);
        SET(CURLOPT_NOSIGNAL, 1L);
        SET(CURLOPT_TIMEOUT_MS, milliseconds(request, "timeout"));
        SET(CURLOPT_CONNECTTIMEOUT_MS, milliseconds(request, "connect"));
        SET(CURLOPT_HTTPHEADER, headers);
        SET(CURLOPT_HEADERFUNCTION, header_data);
        SET(CURLOPT_HEADERDATA, &response);
        SET(CURLOPT_WRITEFUNCTION, body_data);
        SET(CURLOPT_WRITEDATA, &response);
        if (length || !strcmp(method, "POST") || !strcmp(method, "PUT") || !strcmp(method, "PATCH")) {
            SET(CURLOPT_POSTFIELDSIZE, length);
            SET(CURLOPT_POSTFIELDS, body ? (char *)body : "");
        }
        if (!strcmp(method, "HEAD")) SET(CURLOPT_NOBODY, 1L);
        SET(CURLOPT_CUSTOMREQUEST, method);
        code = curl_easy_perform(curl);
        curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &status);
    }
    curl_easy_cleanup(curl);
    curl_slist_free_all(headers);
    curl_slist_free_all(target);
    free(body);
    complete_response(&response, status, code);
    curl_global_cleanup();
}
