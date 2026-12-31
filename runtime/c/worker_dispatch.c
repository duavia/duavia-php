#include "worker.h"
#include <sys/prctl.h>
#include <sys/wait.h>

typedef struct{pid_t pid;const char *connection,*action;} Task;

static void perform(J route,J settings,const char *kind,int report){
    jmp_buf h;
    handler=&h;
    if(setjmp(h))_exit(1);
    reload_config();
    if(!running())_exit(0);
    if(eq(kind,"send")){
        J job=w_lease(route,settings,NULL);
        if(job)w_delivery(job,settings,false);
    }else if(eq(kind,"monitor")){
        J gauges=obj();
        w_aws_monitor(route,gauges);
        const char *line=json(gauges);
        if(write(report,line,strlen(line))<0)_exit(1);
    }else if(S(route,"channel","cloudflare"))w_pull(route,settings,kind);
    else w_aws_consume(route,settings,kind);
    _exit(0);
}

static void schedule(J route,J settings,J metrics,J next,size_t turn,bool priority){
    const char *scope=V(route,"scope_id"),*cid=V(route,"connection_id");
    const char *identity=json(A(txt(scope),txt(cid)));
    if(!get(metrics,scope))put(metrics,scope,obj());
    if(!get(get(metrics,scope),cid))put(get(metrics,scope),cid,obj());
    J gauges=get(get(metrics,scope),cid);
    J actions=A(txt("send"));
    if(!priority&&(S(route,"channel","aws")||S(route,"channel","cloudflare"))){
        if(get(route,"queue_url")&&get(route,"destination"))push(actions,txt("queue_url"));
        if(get(route,"inbound_queue_url"))push(actions,txt("inbound_queue_url"));
        if(S(route,"channel","aws")&&(get(route,"sns_dlq")||get(route,"sqs_dlq")))push(actions,txt("monitor"));
    }
    int slots=W_MIN(32,I(settings,"parallel_deliveries"));
    Task tasks[32];
    int reports[32];
    size_t count=0;
    each(actions,i){
        if(count>=(size_t)slots)break;
        const char *kind=str(at(actions,(i+turn)%len(actions)));
        const char *key=fmt("%s.%s",identity,kind);
        if(num(get(next,key))>time(NULL))continue;
        int pipefd[2];
        if(pipe(pipefd))continue;
        pid_t parent=getpid(),pid=fork();
        if(pid==0){
            close(pipefd[0]);
            prctl(PR_SET_PDEATHSIG,SIGKILL);
            if(getppid()!=parent)_exit(1);
            alarm(I(settings,"lease_seconds"));
            perform(route,settings,kind,pipefd[1]);
        }
        close(pipefd[1]);
        if(pid<0){close(pipefd[0]);continue;}
        tasks[count]=(Task){pid,key,kind};
        reports[count++]=pipefd[0];
    }
    for(size_t i=0;i<count;i++){
        Task t=tasks[i];
        int status=0;
        int rc=waitpid(t.pid,&status,0);
        if(rc<0||!WIFEXITED(status)||WEXITSTATUS(status)){
            put(gauges,"queue_errors",integer(I(gauges,"queue_errors")+1));
            put(next,t.connection,integer(time(NULL)+I(settings,"retry_seconds")));
        }else if(eq(t.action,"monitor")){
            char buf[1024]={0};
            ssize_t n=read(reports[i],buf,sizeof buf-1);
            if(n>0){
                J delta=decode(buf);
                apiEachObject(delta,k,v){put(gauges,k,v);}
            }
            put(next,t.connection,integer(time(NULL)+30));
        }
        close(reports[i]);
    }
}

static int64_t milliseconds(void){
    struct timespec value;
    if(clock_gettime(CLOCK_MONOTONIC,&value))fail(503,"clock");
    return value.tv_sec*1000+value.tv_nsec/1000000;
}

void w_dispatch(void){
    J metrics=obj(),next=obj();
    size_t turn=0;
    int64_t deadline=0;
    while(running()&&!stopping){
        void *point=mark();
        bool priority=milliseconds()<deadline;
        J routes=rows(sql,"SELECT c.* FROM ixl_connections c JOIN ixl_scopes s USING(scope_id) "
            "WHERE s.status='active' AND c.status='active' ORDER BY c.scope_id,c.connection_id");
        J settings=w_settings();
        each(routes,i){
            if(running())schedule(at(routes,i),settings,metrics,next,turn,priority);
        }
        if(!priority){
            turn++;
            update(O("queue_metrics",metrics));
            deadline=milliseconds()+500;
        }
        release(point);
        wake_wait(WAKE_DELIVERY,(int)W_MAX(0,deadline-milliseconds()),-1);
    }
}

void w_consume(J route,J settings,const char *kind,J message){
    w_require(running()&&apiMap(message),409,"queue-payload");
    J queue=get(route,kind);
    J owners=rows(sql,"SELECT * FROM ixl_connections WHERE queue_url=? OR inbound_queue_url=?",queue,queue);
    J current=at(owners,0);
    w_require(len(owners)==1&&S(current,"status","active")&&S(current,"channel",V(route,"channel"))&&
        S(current,kind,str(queue))&&S(current,"scope_id",V(route,"scope_id"))&&
        S(current,"connection_id",V(route,"connection_id"))&&
        (!eq(kind,"queue_url")||S(current,"destination",V(route,"destination"))),409,"queue-owner");
    if(eq(kind,"inbound_queue_url")){
        apiEvent(V(route,"scope_id"),V(route,"connection_id"),V(message,"event_id"),message);
        return;
    }
    J job=w_lease(route,settings,message);
    if(job){w_delivery(job,settings,true);return;}
    J previous=one(sql,"SELECT body FROM ixl_deliveries WHERE scope_id=? AND destination_id=? "
        "AND delivery_id=? AND status IN ('accepted','abandoned','failed','blocked','retry')",
        get(route,"scope_id"),get(route,"connection_id"),get(message,"delivery_id"));
    w_require(previous&&json_object_equal(w_public(w_decode(previous,"body")),message),409,"divergent-delivery");
}
