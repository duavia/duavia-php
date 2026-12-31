#pragma once
#include "service.h"
#include "vault.h"
#include <sys/types.h>
void jobs(int fd);
int listen_jobs(void);
void serve(int fd);
void coordinate(void);
pid_t web_backend(void);
pid_t nginx(void);
pid_t launch(char *const command[]);
int file_lock(const char *name,int flags);
void on_stop(int sig);
void set_health(J state);
