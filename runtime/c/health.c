#include "runtime.h"
#include <errno.h>
#include <fcntl.h>
#include <glob.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/statvfs.h>

int file_lock(const char *name,int flags){
    int fd=open(fmt("%s/%s",home,name),O_RDWR|O_CREAT|O_CLOEXEC|O_NOFOLLOW,0600);
    if(fd<0)fail(503,"lock");
    if(flock(fd,flags)){close(fd);fail(409,"locked");}
    return fd;
}
void publish(const char *scope){
    const char *part=scope&&*scope?md5hex(scope,strlen(scope)):"*";
    char *mask=fmt("%s/sse-%s-*",home,part);
    glob_t files={0};
    int fd=socket(AF_UNIX,SOCK_DGRAM|SOCK_NONBLOCK|SOCK_CLOEXEC,0);
    if(fd<0)return;
    if(!glob(mask,GLOB_NOSORT,NULL,&files)){
        for(size_t i=0;i<files.gl_pathc;i++){
            const char *path=files.gl_pathv[i];
            struct sockaddr_un addr={.sun_family=AF_UNIX};
            if(strlen(path)>=sizeof addr.sun_path)continue;
            strcpy(addr.sun_path,path);
            if(sendto(fd,"1",1,MSG_DONTWAIT,(struct sockaddr *)&addr,sizeof addr)<0&&errno==ECONNREFUSED)unlink(path);
        }
    }
    globfree(&files);close(fd);
}
static J decorate(J state){
    bool paused=exists("paused");
    put(state,"paused",boolean(paused));
    put(state,"configured",boolean(exists("config")));
    put(state,"running",boolean(yes(get(state,"exclusive"))&&!paused&&!eq(val(state,"cdc"),"reconciliation_required")));
    put(state,"at",integer(time(NULL)));
    put(state,"connector",txt("c"));
    return state;
}
J health(void){
    J state=decode(load("health"));
    if(!state)fail(503,"health");
    if(time(NULL)-num(get(state,"at"))>12)put(state,"exclusive",boolean(false));
    return decorate(state);
}
bool running(void){
    void *m=mark();
    bool ok=yes(get(health(),"running"));
    release(m);return ok;
}
void set_health(J state){save("health",json(decorate(state)));}
void update(J patch){
    int fd=file_lock("health.lock",LOCK_EX);
    J state=decode(load("health"));
    if(!state)state=obj();
    const char *prev=copy(val(state,"cdc"));
    bool paused=yes(get(state,"paused"));
    json_object_object_foreach(patch,key,value){put(state,key,value);}
    set_health(state);
    close(fd);
    if(!eq(prev,val(state,"cdc"))||paused!=yes(get(state,"paused")))publish(NULL);
}
void coordinate(void){
    reload_config();
    const char *name=fmt("duavia.%s",val(config,"database"));
    J locked=one(sql,"SELECT GET_LOCK(?,0) AS ok,CONNECTION_ID() AS session_no",txt(name));
    if(!yes(get(locked,"ok")))fail(409,"not-exclusive");
    update(O("exclusive",boolean(true),"mysql",boolean(true),"cdc",txt(exists("reconcile")?"reconciliation_required":"stopped")));
    while(!stopping){
        void *m=mark();
        J check=sql->version<40100?one(sql,"SELECT CONNECTION_ID()=? AS ok",get(locked,"session_no")):
            one(sql,"SELECT IS_USED_LOCK(?)=CONNECTION_ID() AS ok",txt(name));
        if(!yes(get(check,"ok")))break;
        struct statvfs space;
        const char *disk="ok";
        if(!statvfs(home,&space)){
            if(space.f_bfree*10<=space.f_blocks)disk="critical";
            else if(space.f_bfree*5<=space.f_blocks)disk="warning";
        }
        update(O("disk",txt(disk)));
        release(m);sleep(3);
    }
    update(O("exclusive",boolean(false),"mysql",boolean(false)));
}
