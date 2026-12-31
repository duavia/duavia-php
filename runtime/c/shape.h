#pragma once
#include "admin.h"
#include "api.h"
typedef struct {
    DB *db;
    J shape,aliases;
    const char *changing,*joins,*match,*scope,*id;
    bool present;
} Image;
J shape_of(J def);
J validate_shape(J s,J metadata,J previous,J source);
J binding(J s,J f,const char *mode);
J path_parts(J value);
J reference(J s,J f);
const char *join_text(J items,const char *separator);
const char *column(Image *p,const char *table,const char *key);
J expressions(Image *p,J field);
Image project(DB *db,J s,const char *changing,const char *alias,const char *prefix,bool present);
J statements(DB *db,J s,bool external);
