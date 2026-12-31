#include "worker.h"

J w_lease(J route,J settings,J message){
    J args=A(get(route,"scope_id"),get(route,"connection_id"));
    const char *condition="((d.status IN ('pending','retry','queued') AND d.next_attempt_at<=UTC_TIMESTAMP(6)) "
        "OR (d.status='processing' AND d.lease_until<UTC_TIMESTAMP(6)))";
    if(message){
        condition="d.status='queued' AND d.delivery_id=?";
        push(args,get(message,"delivery_id"));
    }
    begin(sql);
    J job=at(query_args(sql,fmt("SELECT d.* FROM ixl_deliveries d JOIN ixl_objects o USING(object_key) "
        "LEFT JOIN ixl_deliveries p ON p.scope_id=d.scope_id AND p.destination_id=d.destination_id "
        "AND p.object_key=d.object_key AND p.local_key=d.local_key AND p.cdc_order<d.cdc_order "
        "AND p.status NOT IN ('accepted','published','abandoned') "
        "WHERE p.delivery_id IS NULL AND o.status='active' AND d.scope_id=? AND d.destination_id=? AND %s "
        "ORDER BY d.cdc_order LIMIT 1 FOR UPDATE OF d SKIP LOCKED",condition),args),0);
    if(!job){commit(sql);return NULL;}
    if(message&&!json_object_equal(message,w_public(w_decode(job,"body"))))fail(409,"divergent-delivery");
    J id=get(job,"delivery_id");
    if(S(job,"status","processing")){
        execute(sql,"UPDATE ixl_delivery_attempts SET finished_at=UTC_TIMESTAMP(6),status='expired',error_code='lease-expired' "
            "WHERE delivery_id=? AND attempt_no=?",id,get(job,"attempt_no"));
    }
    put(job,"lease_id",txt(uuid()));
    put(job,"attempt_no",integer(I(job,"attempt_no")+1));
    w_once(execute(sql,"UPDATE ixl_deliveries SET lease_id=?,lease_until=TIMESTAMPADD(SECOND,?,UTC_TIMESTAMP(6)), "
        "attempt_no=?,status='processing',error_code=NULL WHERE delivery_id=?",get(job,"lease_id"),
        get(settings,"lease_seconds"),get(job,"attempt_no"),id));
    execute(sql,"INSERT INTO ixl_delivery_attempts(delivery_id,attempt_no,started_at,status) "
        "VALUES(?,?,UTC_TIMESTAMP(6),'processing')",id,get(job,"attempt_no"));
    commit(sql);
    return job;
}

J w_result(const char *state,int status,const char *code,int after){
    return O("state",txt(state),"status",status?integer(status):NULL,"code",code&&*code?txt(code):NULL,
        "after",integer(W_MAX(after,0)));
}

J w_error(void){
    const char *state=error_status>=500?"retry":error_status==403||error_status==409?"blocked":"failed";
    return w_result(state,0,error_code,0);
}

static void finish(Channel *channel,J job,J settings,J result){
    J id=get(job,"delivery_id");
    J failures=integer(0);
    if(S(result,"state","retry")){
        J row=one(sql,"SELECT COUNT(*) AS n FROM ixl_delivery_attempts WHERE delivery_id=? AND status IN ('expired','retry')",id);
        failures=integer(num(get(row,"n")));
    }
    J cmd=apiSelect(settings,"max_attempts retry_seconds retry_cap_seconds lease_seconds");
    if(S(result,"code","network-offline"))put(cmd,"max_attempts",integer(num(failures)+2));
    put(cmd,"action",txt("finish"));put(cmd,"failures",failures);
    put(cmd,"state",get(result,"state"));put(cmd,"after",get(result,"after"));
    J reply=w_command(channel,cmd);
    if(channel)w_close(channel);
    require(apiInt(get(reply,"delay"))&&num(get(reply,"delay"))>=0&&
        (S(reply,"state",V(result,"state"))||(S(reply,"state","failed")&&S(result,"state","retry"))),"connector-protocol");
    begin(sql);
    J state=get(reply,"state");
    w_once(execute(sql,"UPDATE ixl_deliveries SET status=?,error_code=?,lease_id=NULL,lease_until=NULL,"
        "next_attempt_at=TIMESTAMPADD(SECOND,?,UTC_TIMESTAMP(6)) WHERE delivery_id=? AND scope_id=? "
        "AND destination_id=? AND status='processing' AND lease_id=? AND lease_until>UTC_TIMESTAMP(6)",
        state,get(result,"code"),get(reply,"delay"),id,get(job,"scope_id"),get(job,"destination_id"),get(job,"lease_id")));
    w_once(execute(sql,"UPDATE ixl_delivery_attempts SET finished_at=UTC_TIMESTAMP(6),status=?,http_status=?,error_code=? "
        "WHERE delivery_id=? AND attempt_no=?",state,get(result,"status"),get(result,"code"),id,get(job,"attempt_no")));
    if(apiIn(str(state),"accepted published abandoned"))sql->wakes|=WAKE_DELIVERY;
    commit(sql);
    publish(V(job,"scope_id"));
}

void w_delivery(J job,J settings,bool queued){
    jmp_buf h,*old=handler;
    handler=&h;
    if(setjmp(h)){
        handler=old;
        finish(NULL,job,settings,w_error());
        return;
    }
    J route=w_permit(job);
    if(!route)fail(403,"unauthorized");
    if(S(route,"channel","network")){
        J result=w_network(job,queued||get(route,"mapping")||get(route,"callback"));
        handler=old;
        finish(NULL,job,settings,result);
        return;
    }
    Channel *pipe=w_open(O("mode",txt("dispatch"),"channel",get(route,"channel"),"from_queue",boolean(queued),
        "event",boolean(get(job,"event_id")!=NULL),"topic",boolean(*V(route,"topic_arn")!=0),
        "queue",boolean(*V(route,"queue_url")!=0)));
    J transport=w_read(pipe,NULL),out=NULL;
    if(S(transport,"transport","cloudflare"))out=w_cloud_publish(pipe,route,job);
    else if(S(transport,"transport","aws"))out=w_aws_publish(pipe,route,job);
    else if(S(transport,"transport","https"))out=w_webhook(pipe,route,job,settings,get(route,"mapping"));
    else fail(503,"connector-protocol");
    handler=old;
    finish(pipe,job,settings,out);
}
