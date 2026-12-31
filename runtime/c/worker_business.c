#include "worker.h"
#include <sys/stat.h>
#include <poll.h>

bool w_defer(Mutation *m){
    if(!apiIn(m->mode,"manual rest plugin"))return false;
    bool manual=eq(m->mode,"manual");
    if(get(m->route,"status")){
        if(manual&&(!S(m->route,"status","approved")||!json_object_equal(m->before,w_decode(m->route,"before_data"))))
            fail(409,"business-review-changed");
        return false;
    }
    execute(dml,"INSERT INTO ixl_business_reviews(request_id,scope_id,route_id,status,before_data) VALUES(?,?,?,?,?)",
        txt(m->request),txt(m->scope),get(m->route,"route_id"),txt(manual?"pending":"dispatch"),txt(json(m->before)));
    w_once(execute(dml,"UPDATE ixl_inbox SET status='pending',lease_id=NULL,lease_until=NULL,"
        "next_attempt_at=IF(?,NULL,UTC_TIMESTAMP(6)),attempt_no=IF(?,0,attempt_no) "
        "WHERE request_id=? AND scope_id=? AND status='processing'",boolean(manual),boolean(manual),txt(m->request),txt(m->scope)));
    return true;
}

const char *worker_plugin(const char *name){
    require(valid_name(name),"business-plugin");
    const char *path=fmt("%s/plugins/%s",home,name);
    struct stat status;
    require(lstat(path,&status)==0&&S_ISREG(status.st_mode)&&!(status.st_mode&0022)&&
        (status.st_mode&0111)&&access(path,X_OK)==0,"business-plugin");
    return path;
}

static J plugin(const char *name,J payload){
    Channel *child=w_spawn(worker_plugin(name));
    w_send(child,payload);
    fclose(child->input);child->input=NULL;
    char data[4098]={0};
    size_t n=0;
    time_t deadline=time(NULL)+30;
    struct pollfd fd={.fd=fileno(child->output),.events=POLLIN};
    while(n<=4096){
        int remain=(int)(deadline-time(NULL));
        w_require(remain>0&&poll(&fd,1,remain*1000)>0,503,"business-plugin-timeout");
        ssize_t size=read(fd.fd,data+n,sizeof(data)-1-n);
        w_require(size>=0,503,"business-plugin");
        if(!size)break;
        n+=(size_t)size;
    }
    require(n<=4096,"business-response");
    w_close(child);
    return decode(data);
}

const char *w_application(Mutation *m,J payload){
    const char *target=V(m->route,"target");
    J result=NULL;
    if(eq(m->mode,"plugin"))result=plugin(target,payload);
    else{
        const char *secret=unseal(V(m->route,"token"));
        J headers=O("Authorization",txt(fmt("Bearer %s",secret)),"Content-Type",txt("application/json"),
            "Idempotency-Key",txt(m->request),"IXL-Correlation-Id",get(m->row,"correlation_id"));
        const char *data=json(payload);
        J response=w_fetch(NULL,"POST",target,headers,data,strlen(data),eq(m->op,"create")?4096:0,5,30,1);
        int status=I(response,"status");
        if(status!=200&&status!=201&&status!=204){
            int code=status==408||status==429||status>=500?503:status==409||status==412?409:422;
            fail(code,fmt("business-http-%d",status));
        }
        result=w_decode(response,"body");
    }
    J value=get(result,"local_id");
    if(eq(m->op,"create"))require(apiString(value)||apiInt(value),"business-local-id");
    return str(value);
}

const char *w_procedure(Mutation *m,const char *target,J payload){
    DB *db=m->store;
    const char *driver=dialect(db),*routine="";
    char *state=NULL;
    for(char *part=strtok_r(copy(target),".",&state);part;part=strtok_r(NULL,".",&state))
        routine=fmt("%s%s%s",routine,*routine?".":"",quote(db,part));
    require(*routine,"business-procedure");
    J input=txt(json(payload)),row=NULL;
    if(eq(driver,"oracle"))return w_ooutput(db,fmt("BEGIN %s(?,?); END;",routine),A(input));
    if(eq(driver,"postgresql"))row=one(db,fmt("CALL %s(?,NULL)",routine),input);
    else if(eq(driver,"sqlserver"))
        row=one(db,fmt("SET NOCOUNT ON; DECLARE @k nvarchar(1024); EXEC %s ?,@k OUTPUT; SELECT @k AS local_id",routine),input);
    else{
        require(!eq(driver,"sqlite"),"business-procedure");
        execute(db,"SET @ixl_local_id=NULL");
        execute(db,fmt("CALL %s(?,@ixl_local_id)",routine),input);
        row=one(db,"SELECT @ixl_local_id AS local_id");
    }
    return V(row,str(at(apiKeys(row),0)));
}

void w_business(Mutation *m){
    J acl=apiGrantRule(sql,m->scope,m->cid,m->key,"inbound",m->op);
    w_require(acl,403,"operation-denied");
    J payload=apiSelect(m->row,"request_id scope_id connection_id object_key operation external_id correlation_id root_event_id");
    put(payload,"local_key",decode(m->local));put(payload,"data",m->data);put(payload,"expected",m->expected);
    put(payload,"record_filter",get(acl,"record_filter"));
    const char *local=NULL;
    if(eq(m->mode,"procedure"))local=w_procedure(m,V(m->route,"target"),payload);
    else{
        require(apiIn(m->mode,"rest plugin")&&S(m->route,"status","dispatch"),"business-route");
        if(m->store!=dml)rollback(m->store);
        local=w_application(m,payload);
        if(m->store!=dml)begin(m->store);
    }
    if(eq(m->op,"create")){
        require(apiID(txt(local),160),"business-local-id");
        m->local=copy(json(A(txt(local))));
    }
    if(eq(m->op,"delete"))w_require(!w_exists(m->store,V(m->def,"root"),w_identity(m)),409,"business-delete");
}
