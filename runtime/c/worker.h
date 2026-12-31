#pragma once
#include "service.h"
#include "api.h"
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <sys/types.h>

typedef struct {
    pid_t pid;
    FILE *input, *output;
} Channel;

typedef struct {
    J row, def, route, before, after, data, expected;
    DB *store;
    const char *scope,*cid,*key,*op,*request,*external,*local,*mode;
} Mutation;

void workers(void);
J worker_point(int init);
J cdc_prepare(J cfg,J body,J tables);
typedef struct {J targets,columns,keys,refresh;} Changes;
const char *w_consume_cdc(DB *db,J models,J state,Changes *changes);
const char *w_pg_changes(DB *db,J settings,const char *position,Changes *changes);
const char *w_versions(DB *db,J settings,const char *position,Changes *changes);
void w_record(Changes *changes,const char *table,J data);
J w_high(DB *db);
J worker_http(const char *method,const char *url,J headers,const char *body,size_t length,int maximum);
void worker_validate_queues(J route,J identity);
J worker_secret(J route,const char *kind);
typedef enum {W_PUBLIC=0,W_INTERNAL=1,W_SAP} HttpPolicy;
typedef struct {const char *ip;bool sap_only;} WorkerAddress;
WorkerAddress worker_ip(const char *url,HttpPolicy policy);
const char *worker_plugin(const char *name);
Channel *w_open(J config);
void w_send(Channel *channel,J data);
J w_read(Channel *channel,const char *kind);
void w_close(Channel *channel);
void w_close_fds(void);
J w_command(Channel *channel,J data);
J w_fetch(Channel *channel,const char *method,const char *url,J headers,const char *body,size_t length,int maximum,int connect,int timeout,HttpPolicy policy);
void w_capture(void);
void w_checkpoint(Channel *channel,J message);
void w_plan(Channel *channel,J command);
void w_inbox(void);
void w_complete(DB *db,J row,J result);
const char *w_write(J row,J data,J expected);
bool w_defer(Mutation *m);
void w_business(Mutation *m);
void w_dml(Mutation *m);
void w_sync(void);
void w_bind_log(J cfg);
bool w_watches_log(J source);
void w_follow_log(J source);
bool w_only_internal(int fd,off_t from,off_t end);
bool w_sync_once(J cfg);
bool w_compare(DB *db,J model);
void w_export(void);
void w_expire(void);
void w_dispatch(void);
J w_route(J route,const char *scope,const char *cid,const char *key,const char *op);
J w_permit(J job);
J w_public(J body);
const char *w_digest(J data);
J w_lease(J route,J settings,J message);
J w_result(const char *state,int status,const char *code,int after);
void w_delivery(J job,J settings,bool queued);
J w_network(J job,bool invalid);
J w_webhook(Channel *channel,J route,J job,J settings,J mapping);
J w_cloud_publish(Channel *channel,J route,J job);
J w_aws_publish(Channel *channel,J route,J job);
void w_aws_validate(J route,J identity);
void w_pull(J route,J settings,const char *kind);
void w_consume(J route,J settings,const char *kind,J message);
J w_queue_identity(J route);
J w_settings(void);
void w_change(DB *db,J def,const char *scope,J old,J next,J origin,J root,J correlation);
J w_previous(DB *db,const char *key,const char *scope,const char *local);
J w_identity(Mutation *m);
bool w_exists(DB *db,const char *table,J keys);
const char *w_ooutput(DB *db,const char *call,J args);
J w_decode(J row,const char *key);
J w_error(void);
J w_grants(J event,J data);
J w_fields(J acl,J def,J event);
void w_insert(DB *db,J event,J cid,J endpoint,J body);
Channel *w_spawn(const char *file);
J w_aws_call(Channel *p,J id,const char *service,const char *action,J inputs);
J w_iam(void);
J w_http_result(J reply);
const char *w_application(Mutation *m,J payload);
const char *w_procedure(Mutation *m,const char *target,J payload);
typedef struct {J changes,types,tables,links,tenants; const char *generated;} Bindings;
Bindings w_bindings(Mutation *m);
void w_require(bool ok,int status,const char *code);
void w_once(int64_t count);
void w_aws_consume(J route,J settings,const char *kind);
void w_aws_monitor(J route,J snapshot);
J w_sign_headers(const char *url,const char *method,J headers,const char *body,size_t length,J key);
#define V(o,k) val(o,k)
#define I(o,k) ((int)num(get(o,k)))
#define B(o,k) yes(get(o,k))
#define S(o,k,x) eq(val(o,k),x)
#define W_MAX(a,b) ((a)>(b)?(a):(b))
#define W_MIN(a,b) ((a)<(b)?(a):(b))
