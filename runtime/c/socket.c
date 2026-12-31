#include "runtime.h"
#include "api.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>

static J dispatch(const char *command,J args){
    if(eq(command,"install")||eq(command,"maintenance")){
        file_lock("setup.lock",LOCK_EX);
        reload_config();
        return setup(command,str(at(args,0)),at(args,1)?at(args,1):obj());
    }
    if(!yes(get(health(),"exclusive")))fail(503,"not-exclusive");
    reload_config();
    if(!config)fail(503,"setup-required");
    if(eq(command,"manage")){
        J actor=at(args,0),body=at(args,2);
        const char *action=str(at(args,1));
        require(apiMap(actor)&&apiMap(body)&&*val(actor,"admin")&&*val(actor,"scope"),"permission");
        const char *actions[]={"refreshSchema","plan","apply","objectState","partnerPlan","partnerApply",
            "integrationPlan","integrationApply","aiSettings","aiSuggest","simulationOptions","simulationRun",NULL};
        for(int i=0;actions[i];i++)if(eq(action,actions[i]))return designer(actor,action,body);
        return admin(actor,action,body);
    }
    if(!eq(command,"validateProfile")&&!running())fail(503,"unavailable");
    return api(command,args);
}
static J read_job(int fd){
    const size_t limit=16u<<20;
    char *frame=alloc(limit+1);
    size_t n=0;
    while(n<limit){
        ssize_t got=read(fd,frame+n,limit-n);
        if(got<0&&errno==EINTR)continue;
        if(got<=0)fail(400,"invalid-request");
        n+=(size_t)got;
        if(frame[n-1]=='\n'){
            J request=apiJSON(frame,n);
            require(apiArray(request)&&len(request)==2&&apiString(at(request,0))&&apiArray(at(request,1)),"invalid-request");
            return dispatch(str(at(request,0)),at(request,1));
        }
    }
    fail(413,"limit");
}
void jobs(int fd){
    alarm(285);
    jmp_buf h;handler=&h;
    J reply=arr();
    if(setjmp(h)){
        handler=NULL;
        push(reply,integer(error_status));push(reply,txt(error_code));
    }else{
        J result=read_job(fd);
        push(reply,integer(200));push(reply,result);
    }
    const char *p=json(reply);size_t left=strlen(p);
    while(left){
        ssize_t n=write(fd,p,left);
        if(n<0&&errno==EINTR)continue;
        if(n<=0)break;
        left-=(size_t)n;p+=n;
    }
    close(fd);
    _exit(0);
}
int listen_jobs(void){
    struct sockaddr_un addr={.sun_family=AF_UNIX};
    int n=snprintf(addr.sun_path,sizeof addr.sun_path,"%s/jobs.sock",home);
    if(n<1||(size_t)n>=sizeof addr.sun_path)fail(503,"socket-path");
    int fd=socket(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0);
    unlink(addr.sun_path);
    if(fd<0||bind(fd,(struct sockaddr *)&addr,sizeof addr)||listen(fd,64))fail(503,"listen");
    return fd;
}
