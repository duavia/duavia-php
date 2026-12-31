#pragma once
#include "../service.h"
#include <archive.h>
#include <archive_entry.h>
#include <sys/stat.h>
#define GS1 "https://ref.gs1.org/standards/epcis/2.0.0/"
char *download(const char *url,const char *digest,size_t max,size_t *size);
struct archive *unpack(const char *url,const char *digest);
char *extract(struct archive *a,struct archive_entry *entry);
void store(const char *name,const char *data);
void xml_schemas(void);
