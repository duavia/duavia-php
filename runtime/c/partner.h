#pragma once
#include "admin.h"
#include "api.h"

J plan_object(DB *db,J metadata,J def);
void prepare_object(DB *db,J plan,bool partner);
void activate_object(DB *db,J plan,bool partner);
J partner(J actor,const char *action,J body);
J partner_owner(DB *db,J metadata,J def,J spec,const char *name);
void partner_grants(J def,J item,J rule,const char *destination,J grants,J links);
bool partner_report(J actor,J def,J item,J grants,J links,const char *destination,J results);
J partner_activate(DB *db,J actor,J body,J request,J plans,J objects,const char *endpoint,bool single);
const char *partner_base(const char *url);
void partner_path(const char *path,bool placeholder);
