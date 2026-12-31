#include "worker.h"
#include <sys/prctl.h>
#include <sys/wait.h>

typedef void (*Work)(void);
typedef struct{Work task;int interval;int timeout;pid_t pid;} Role;

static bool iteration(Work work){
    void *point=mark();
    jmp_buf h;
    jmp_buf *previous=handler;
    handler=&h;
    if(!setjmp(h)){
        sql=NULL;dml=NULL;config=NULL;
        reload_config();
        if(running())work();
    }else if(work==w_capture&&running()&&(!yes(get(config,"legacyMysql"))||eq(error_code,"source-changed"))){
        handler=previous;
        if(sql&&sql->active)rollback(sql);
        update(O("cdc",txt("reconciliation_required")));
        save("reconcile","1");
        if(sql)execute(sql,"UPDATE ixl_cdc_offsets SET blocked=TRUE WHERE slot=1");
        publish("");
    }
    handler=previous;
    bool watching=work==w_sync&&w_watches_log(get(config,"source"));
    release(point);
    return watching;
}

static void supervise(Role role,pid_t parent){
    signal(SIGTERM,SIG_DFL);
    signal(SIGALRM,SIG_DFL);
    signal(SIGPIPE,SIG_IGN);
    prctl(PR_SET_PDEATHSIG,SIGTERM);
    while(getppid()==parent&&!stopping){
        void *point=mark();
        bool watched=false;
        if(running()&&!exists("reconcile")){
            alarm(role.timeout);
            watched=iteration(role.task);
            alarm(0);
        }
        release(point);
        if(role.task==w_sync)wake_wait(WAKE_SOURCE,watched?1000:role.interval,-1);
        else usleep(role.interval*1000);
    }
    _exit(0);
}

void workers(void){
    Role roles[]={
        {w_capture,1000,0,0},{w_inbox,250,600,0},{w_dispatch,500,0,0},
        {w_export,1000,300,0},{w_sync,5000,1800,0},{w_expire,60000,300,0}
    };
    pid_t self=getpid(),parent=getppid();
    signal(SIGCHLD,SIG_DFL);
    prctl(PR_SET_PDEATHSIG,SIGTERM);
    while(!stopping&&getppid()==parent){
        for(size_t i=0;i<sizeof roles/sizeof *roles;i++){
            Role *r=roles+i;
            if(r->pid>0&&waitpid(r->pid,NULL,WNOHANG)==0)continue;
            r->pid=fork();
            if(r->pid==0)supervise(*r,self);
        }
        sleep(1);
    }
    for(size_t i=0;i<sizeof roles/sizeof *roles;i++)if(roles[i].pid>0)kill(roles[i].pid,SIGTERM);
    for(size_t i=0;i<sizeof roles/sizeof *roles;i++)if(roles[i].pid>0)waitpid(roles[i].pid,NULL,0);
}
