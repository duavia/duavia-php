#pragma once
#include <json-c/json.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <setjmp.h>
#include <unistd.h>
#include <signal.h>
typedef struct json_object *J;
typedef struct database DB;
struct database { void *conn; const char *driver; int64_t last; bool active,managed; int version; unsigned wakes; };
enum { WAKE_OUTBOX=1,WAKE_DELIVERY=2,WAKE_SOURCE=4 };
void wake_init(void);
void wake_post(unsigned flags);
int wake_wait(unsigned flag,int timeout,int extra);
J external_query(DB *db,const char *q,J args,int64_t *affected);
void external_transaction(DB *db,const char *verb);
void external_close(void *db);
J named(J items,const char *name);
J fields(J def);
bool type_compatible(J field,J column,J previous);
extern DB *sql,*dml;
extern J config;
extern const char *home,*root,*master,*binary;
extern volatile sig_atomic_t stopping;
extern jmp_buf *handler;
extern int error_status;
extern const char *error_code;
_Noreturn void fail(int status,const char *code);
void require(bool ok,const char *code);
void *alloc(size_t n);
char *fmt(const char *format,...) __attribute__((format(printf,1,2)));
char *copy(const char *text);
void defer(void (*cleanup)(void *),void *resource);
void *mark(void);
void release(void *point);

J own(J value);
J obj(void);
J arr(void);
J txt(const char *s);
J bytes(const void *p,size_t n);
J integer(int64_t n);
J boolean(bool b);
J get(J parent,const char *name);
J at(J array,size_t index);
size_t len(J value);
void put(J parent,const char *key,J value);
void push(J array,J value);
bool has(J parent,const char *key);
const char *str(J value);
const char *val(J parent,const char *key);
int64_t num(J value);
bool yes(J value);
bool eq(const char *a,const char *b);
bool contains(J array,const char *s);
const char *json(J value);
J decode(const char *s);
#include <sched.h>
#define clone dv_clone
J clone(J value);
J dv_object(const char *first,...);
J dv_list(size_t count,const J *values);
#define O(...) dv_object(__VA_ARGS__,(const char *)NULL)
#define A(...) dv_list(sizeof((J[]){__VA_ARGS__})/sizeof(J),(J[]){__VA_ARGS__})
#define each(a,i) for(size_t i=0;i<len(a);++i)

char *token(void);
char *uuid(void);
char *md5hex(const void *data,size_t size);
char *base64(const void *data,size_t size,bool url);
unsigned char *unbase64(const char *text,size_t *size);
char *seal(const char *text);
char *unseal(const char *text);
char *load(const char *name);
char *file_text(const char *path);
bool exists(const char *name);
void save(const char *name,const char *text);
void erase(const char *name);
void configure(J cfg);
void publish(const char *scope);
J health(void);
void update(J patch);
bool running(void);
void reload_config(void);

DB *connect_db(J cfg,J login);
const char *mysql_socket_path(J cfg);
const char *mysql_status(J cfg);
const char *mysql_identity(J cfg);
char *mysql_schema(const char *data,int version);
const char *mysql_statement(DB *db,const char *q,J *args);
const char *mysql_replace(const char *text,const char *old,const char *replacement);
void mysql_session(DB *db,int version);
bool mysql_legacy(DB *db);
DB *source_db(J cfg);
void w_odbc_open(DB *db,J cfg);
const char *dialect(DB *db);
const char *quote(DB *db,const char *name);
bool valid_name(const char *name);
bool valid_key(const char *name);
J rows(DB *db,const char *query,...);
J one(DB *db,const char *query,...);
int64_t execute(DB *db,const char *query,...);
J query_args(DB *db,const char *query,J args);
int64_t exec_args(DB *db,const char *query,J args);
int64_t insert_id(DB *db);
void begin(DB *db);
void commit(DB *db);
void rollback(DB *db);
J catalog(DB *db);
J source_catalog(J cfg,bool install);
J source_record(DB *db,J def,const char *scope,const char *local);
void source_records(DB *db,J def,void (*visit)(const char *scope,J row,void *arg),void *arg);

J setup(const char *command,const char *action,J body);
J admin(J actor,const char *action,J body);
J api(const char *command,J args);
J designer(J actor,const char *action,J body);
J preview(const char *scope,const char *connection,J body);
void workers(void);
void reconciliation(void);
