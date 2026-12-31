#pragma once
#include "../vault.h"

typedef struct {
    unsigned char material[32];
    const char *id,*lock;
    J session;
    DB *db;
} Rotation;

void rotate_database(void);
void rotate_begin(Rotation *r);
void rotate_commit(Rotation *r);
bool rotate_current(Rotation *r,const char *encoded);
const char *rotate_plain(Rotation *r,const char *encoded);
void rotate_files(Rotation *r,bool write);
void rotate_credentials(Rotation *r,bool write);
