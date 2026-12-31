#pragma once
#include "database.h"
#include <sys/stat.h>
#include <fcntl.h>
#include <errno.h>
#include <openssl/crypto.h>

extern const char *base,*pending;
extern bool docker;
const char *variable(const char *key);
unsigned int uid_for(const char *key);
void sync_folder(const char *dir);
void store(const char *folder,const char *name,const void *data,size_t n,mode_t mode,bool service);
bool present(const char *path);
void rotate_host(const char *action);
void archive_host(const char *action,const char *path);
void client_sql(J target,J tables,int fd,bool importing);
void legacy_archive(J target,J login,J tables,int fd,bool importing);
J client_target(void);
void exact_read(int fd,void *data,size_t n);
void exact_write(int fd,const void *data,size_t n);
bool same(const char *a,const char *b);
void check_status(bool paused);
void w_close_fds(void);
