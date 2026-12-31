#include "worker.h"
#include "admin.h"
#include <errno.h>
#include <fcntl.h>
#include <sys/prctl.h>
#include <sys/wait.h>

void w_once(int64_t count){w_require(count==1,409,"lease-expired");}
J w_decode(J row,const char *key){return decode(V(row,key));}

static void reap(Channel *p,bool aborting){
    if(p->pid<=0)return;
    if(aborting)kill(p->pid,SIGKILL);
    if(p->input)fclose(p->input);
    if(p->output)fclose(p->output);
    int status=0;
    pid_t pid;
    do{pid=waitpid(p->pid,&status,0);}while(pid<0&&errno==EINTR);
    p->pid=0;
    if(!aborting)w_require(pid>0&&WIFEXITED(status)&&WEXITSTATUS(status)==0,503,"connector-exit");
}
void w_close(Channel *p){reap(p,false);}
static void kill_channel(void *p){reap(p,true);}

Channel *w_spawn(const char *file){
    int in[2],out[2];
    Channel *p=alloc(sizeof(*p));
    defer(kill_channel,p);
    w_require(pipe2(in,O_CLOEXEC)==0,503,"connector-pipe");
    if(pipe2(out,O_CLOEXEC)){close(in[0]);close(in[1]);fail(503,"connector-pipe");}
    pid_t parent=getpid();
    p->pid=fork();
    if(p->pid==0){
        signal(SIGTERM,SIG_DFL);
        prctl(PR_SET_PDEATHSIG,SIGKILL);
        if(getppid()!=parent||dup2(in[0],STDIN_FILENO)<0||dup2(out[1],STDOUT_FILENO)<0)_exit(126);
        w_close_fds();
        execl(file,file,(char *)0);
        _exit(127);
    }
    close(in[0]);close(out[1]);
    if(p->pid<0){close(in[1]);close(out[0]);fail(503,"connector-start");}
    p->input=fdopen(in[1],"w");
    p->output=fdopen(out[0],"r");
    w_require(p->input&&p->output,503,"connector-pipe");
    return p;
}

void w_send(Channel *p,J data){
    const char *line=json(data);
    w_require(strlen(line)<64*1024*1024&&fprintf(p->input,"%s\n",line)>=0&&fflush(p->input)==0,503,"connector-write");
}

J w_read(Channel *p,const char *type){
    char *line=NULL;
    size_t size=0;
    ssize_t n=getline(&line,&size,p->output);
    J out=n>0&&n<=64*1024*1024?decode(line):NULL;
    free(line);
    w_require(apiMap(out)&&(!type||S(out,"type",type)),503,"connector-read");
    return out;
}

Channel *w_open(J options){
    Channel *p=w_spawn(binary);
    w_send(p,options);
    return p;
}

J w_command(Channel *p,J data){
    if(p){w_send(p,data);return w_read(p,NULL);}
    put(data,"mode",txt("delivery"));
    Channel *once=w_open(data);
    J out=w_read(once,NULL);
    w_close(once);
    return out;
}

J w_settings(void){
    J result=adm_settings();
    put(result,"lease_seconds",integer(W_MAX(I(result,"lease_seconds"),I(result,"timeout_seconds")+60)));
    return result;
}
