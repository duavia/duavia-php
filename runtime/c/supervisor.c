#include "runtime.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <sys/prctl.h>
#include <sys/wait.h>
#include <sys/socket.h>

volatile sig_atomic_t stopping;
void on_stop(int sig){(void)sig;stopping=1;}
static pid_t children[5],clients[32];
static int server_fd;

static pid_t child(void){
    pid_t parent=getpid(),pid=fork();
    if(pid<0)fail(503,"fork");
    if(!pid){
        setpgid(0,0);
        signal(SIGINT,SIG_DFL);signal(SIGTERM,SIG_DFL);
        prctl(PR_SET_PDEATHSIG,SIGTERM);
        if(getppid()!=parent)_exit(1);
        close(server_fd);
    }else setpgid(pid,pid);
    return pid;
}
pid_t launch(char *const command[]){
    pid_t pid=child();
    if(!pid){
        if(chdir(home))_exit(126);
        execvp(command[0],command);_exit(127);
    }
    return pid;
}
static void reconcile_loop(void){
    reload_config();
    while(!stopping){
        void *m=mark();
        jmp_buf local;
        handler=&local;
        if(!setjmp(local)){
            if(running())reconciliation();
        }else{
            handler=NULL;
            rollback(sql);rollback(dml);
        }
        handler=NULL;
        release(m);
        sleep(1);
    }
}
static void reaped(pid_t pid){
    for(size_t i=0;i<32;i++)if(clients[i]==pid)clients[i]=0;
    for(int i=0;i<5;i++){
        if(children[i]!=pid)continue;
        kill(-pid,SIGKILL);
        children[i]=0;
        if(i<2)stopping=1;
        if(i==2){
            update(O("exclusive",boolean(false),"mysql",boolean(false)));
            for(int j=3;j<=4;j++)if(children[j])kill(-children[j],SIGTERM);
        }
    }
}
static void start_workers(void){
    if(!exists("config"))return;
    if(!children[2]){
        children[2]=child();
        if(!children[2]){coordinate();_exit(0);}
        return;
    }
    if(!yes(get(health(),"exclusive")))return;
    if(!children[3]){
        children[3]=child();
        if(!children[3]){workers();_exit(0);}
    }
    if(!children[4]){
        children[4]=child();
        if(!children[4]){reconcile_loop();_exit(0);}
    }
}
static void accept_job(int fd){
    size_t i=0;
    while(i<32&&clients[i])i++;
    if(i==32){usleep(25000);return;}
    int peer=accept(fd,NULL,NULL);
    if(peer<0)return;
    fcntl(peer,F_SETFD,FD_CLOEXEC);
    clients[i]=child();
    if(!clients[i])jobs(peer);
    close(peer);
}
static void signal_all(int sig){
    for(int i=0;i<5;i++)if(children[i])kill(-children[i],sig);
    for(int i=0;i<32;i++)if(clients[i])kill(-clients[i],sig);
}
void serve(int fd){
    server_fd=fd;
    set_health(O("exclusive",boolean(false),"mysql",boolean(false),"cdc",txt("stopped"),"cdc_lag_ms",integer(0)));
    signal(SIGTERM,on_stop);signal(SIGINT,on_stop);signal(SIGPIPE,SIG_IGN);
    children[0]=web_backend();children[1]=nginx();
    time_t tick=0;
    struct pollfd s={.fd=fd,.events=POLLIN};
    while(!stopping){
        void *m=mark();
        pid_t pid;
        while((pid=waitpid(-1,NULL,WNOHANG))>0)reaped(pid);
        if(!stopping&&time(NULL)!=tick){tick=time(NULL);start_workers();}
        if(!stopping&&poll(&s,1,200)>0&&(s.revents&POLLIN))accept_job(fd);
        release(m);
    }
    close(fd);erase("jobs.sock");
    signal_all(SIGTERM);
    time_t end=time(NULL)+10;
    while(time(NULL)<end){
        pid_t p=waitpid(-1,NULL,WNOHANG);
        if(p<0&&errno==ECHILD)break;
        if(p>0)reaped(p);else usleep(100000);
    }
    signal_all(SIGKILL);
    update(O("exclusive",boolean(false),"mysql",boolean(false)));
}
