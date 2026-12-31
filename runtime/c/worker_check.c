#include "worker.h"
#include <dirent.h>
#include <sys/syscall.h>
void w_require(bool ok,int status,const char *code){if(!ok)fail(status,code);}

void w_close_fds(void){
#ifdef SYS_close_range
    if(!syscall(SYS_close_range,3u,~0u,0u))return;
#endif
    DIR *dir=opendir("/proc/self/fd");
    if(!dir)_exit(126);
    struct dirent *entry;
    while((entry=readdir(dir))){
        int fd=atoi(entry->d_name);
        if(fd>2&&fd!=dirfd(dir))close(fd);
    }
    closedir(dir);
}
