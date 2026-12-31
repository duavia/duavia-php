#include "runtime.h"
#include <sys/file.h>
#include <sys/stat.h>
#include <limits.h>
#include <libgen.h>
#include <ctype.h>

static const char *path(const char *variable,const char *initial){
    const char *value=getenv(variable);
    if(!value||!*value)value=initial;
    require(*value=='/',"invalid-path");
    for(const char *s=value;*s;s++)require(isalnum((unsigned char)*s)||strchr("_./-",*s),"invalid-path");
    return value;
}
int main(void){
    umask(0077);
    if(!geteuid())fail(403,"unprivileged-user-required");
    root=path("DUAVIA_ROOT","/app/duavia");
    home=path("DUAVIA_HOME","/var/lib/duavia");
    master=path("DUAVIA_MASTER","/run/secrets/master");
    require(eq(load("connector"),"c"),"invalid-connector");
    char exe[PATH_MAX];
    ssize_t n=readlink("/proc/self/exe",exe,sizeof exe);
    require(n>0&&n<(ssize_t)sizeof exe,"service-path");
    exe[n]=0;
    binary=fmt("%s/duavia-cdc-c",dirname(exe));
    if(access(binary,X_OK))fail(503,"connector");
    if(setenv("PATH",fmt("%s:/usr/sbin:/usr/local/sbin",getenv("PATH")?getenv("PATH"):"/usr/bin:/bin"),1))fail(503,"path");
    file_lock("service.lock",LOCK_EX|LOCK_NB);
    initialize_key(master);
    save("mysql-verify.cnf","[client]\nprotocol=TCP\nssl-mode=VERIFY_IDENTITY\n");
    if(exists("config")){
        J cfg=decode(unseal(load("config")));
        require(cfg!=NULL,"invalid-config");
        if(*val(cfg,"mysqlCa"))save("mysql-ca.pem",val(cfg,"mysqlCa"));
    }
    serve(listen_jobs());
    return 0;
}
