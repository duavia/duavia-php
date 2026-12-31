#ifndef DUAVIA_RESPONSE_H
#define DUAVIA_RESPONSE_H

#include "worker.h"
#include <curl/curl.h>

typedef struct {
    Json *headers, *cookies;
    unsigned char *body;
    size_t maximum, capacity, length, metadata;
    bool too_large, discarded;
} Response;

size_t body_data(char *data, size_t width, size_t n, void *receiver);
size_t header_data(char *line, size_t width, size_t n, void *receiver);
void complete_response(Response *response, long status, CURLcode code);

#endif
