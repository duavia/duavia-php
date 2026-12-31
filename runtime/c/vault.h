#pragma once
#include "service.h"
void initialize_key(const char *file);
const char *key_id(void);
char *seal_with(const unsigned char *material,const char *id,const char *text);
char *unseal_with(const unsigned char *material,const char *id,const char *text);
void random_data(unsigned char *out,size_t n);
void write_file(const char *path,const void *data,size_t size);
void *read_file(const char *path,size_t *size);
