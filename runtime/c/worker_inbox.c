#include "worker.h"

static J reserve(void){
    begin(sql);
    J row=one(sql,"SELECT i.request_id,i.scope_id FROM ixl_inbox i JOIN ixl_objects o USING(object_key) "
        "WHERE o.status='active' AND i.operation<>'export' AND "
        "((i.status='pending' AND i.next_attempt_at<=UTC_TIMESTAMP(6)) "
        "OR (i.status='processing' AND i.lease_until<=UTC_TIMESTAMP(6))) "
        "ORDER BY i.next_attempt_at,i.request_id LIMIT 1 FOR UPDATE SKIP LOCKED");
    if(row){
        put(row,"lease_id",txt(token()));
        w_once(execute(sql,"UPDATE ixl_inbox SET lease_id=?,lease_until=UTC_TIMESTAMP(6)+INTERVAL 90 SECOND,"
            "status='processing',attempt_no=attempt_no+1 WHERE request_id=?",get(row,"lease_id"),get(row,"request_id")));
    }
    commit(sql);
    return row;
}

static J locked(DB *db,J task){
    J row=one(db,"SELECT * FROM ixl_inbox WHERE request_id=? AND scope_id=? AND status='processing' "
        "AND lease_id=? AND lease_until>UTC_TIMESTAMP(6) FOR UPDATE",get(task,"request_id"),get(task,"scope_id"),get(task,"lease_id"));
    w_require(row!=NULL,409,"lease-expired");
    return row;
}

void w_complete(DB *db,J row,J result){
    J request=get(row,"request_id");
    put(result,"request_id",request);
    w_once(execute(db,"UPDATE ixl_inbox SET status=?,result=?,lease_until=NULL,lease_id=NULL WHERE request_id=?",
        get(result,"status"),txt(json(result)),request));
    J callback=one(sql,"SELECT c.callback,i.object_key,i.correlation_id FROM ixl_connections c "
        "JOIN ixl_inbox i USING(scope_id,connection_id) WHERE c.scope_id=? AND c.connection_id=? "
        "AND i.request_id=? AND c.callback IS NOT NULL AND c.status='active'",
        get(row,"scope_id"),get(row,"connection_id"),request);
    if(!callback)return;
    put(result,"correlation_id",get(callback,"correlation_id"));
    J event=O("scope_id",get(row,"scope_id"),"object_key",get(callback,"object_key"),"request_id",request);
    w_insert(db,event,get(row,"connection_id"),get(callback,"callback"),result);
}

static void denied(Channel *pipe,J task){
    const char *reason=error_status>=500?"retry":error_status==409?"conflict":"rejected";
    J code=txt(error_code);
    if(dml->active)rollback(dml);
    w_send(pipe,O("status",txt(reason)));
    J decision=w_read(pipe,"finish");
    begin(sql);
    J row=locked(sql,task);
    if(S(decision,"status","retry")&&eq(reason,"retry")){
        w_once(execute(sql,"UPDATE ixl_inbox SET status='pending',lease_id=NULL,lease_until=NULL,"
            "next_attempt_at=TIMESTAMPADD(SECOND,?,UTC_TIMESTAMP(6)) WHERE request_id=?",
            get(decision,"delay"),get(row,"request_id")));
    }else{
        require(apiIn(V(decision,"status"),"conflict rejected"),"connector-protocol");
        w_complete(sql,row,O("status",get(decision,"status"),"problem",code));
    }
    commit(sql);
}

static void process(Channel *pipe,J task){
    begin(dml);
    J row=locked(dml,task);
    w_send(pipe,O("task",boolean(true),"attempt",integer(I(row,"attempt_no"))));
    w_read(pipe,"authorize");
    jmp_buf h,*old=handler;
    handler=&h;
    if(setjmp(h)){
        handler=old;
        denied(pipe,task);
        return;
    }
    J data=w_decode(row,"data"),expected=w_decode(row,"expected");
    apiCheck(sql,V(row,"scope_id"),V(row,"connection_id"),V(row,"object_key"),V(row,"operation"),data,expected);
    w_send(pipe,O("status",txt("ok")));
    w_read(pipe,"write");
    w_require(running(),503,"paused");
    const char *id=w_write(row,data,expected);
    handler=old;
    w_send(pipe,O("status",txt(id?"ok":"deferred")));
    J decision=w_read(pipe,"finish");
    if(!id)require(S(decision,"status","deferred"),"connector-protocol");
    else{
        require(S(decision,"status","applied"),"connector-protocol");
        w_complete(dml,row,O("status",txt("applied"),"external_id",txt(id)));
    }
    commit(dml);
}

void w_inbox(void){
    Channel *pipe=w_open(O("mode",txt("inbox")));
    for(int i=0;i<50;i++){
        void *point=mark();
        w_read(pipe,"reserve");
        J task=running()?reserve():NULL;
        if(!task){
            w_send(pipe,O("task",boolean(false)));
            break;
        }
        process(pipe,task);
        publish(V(task,"scope_id"));
        w_send(pipe,O("ok",boolean(true)));
        release(point);
    }
    w_close(pipe);
}
