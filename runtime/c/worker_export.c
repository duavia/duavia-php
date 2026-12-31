#include "worker.h"

static bool pressure(const char *scope,const char *conn){
    J settings=w_settings();
    J status=one(sql,"SELECT backpressure FROM ixl_connections WHERE scope_id=? AND connection_id=?",txt(scope),txt(conn));
    J jobs=one(sql,"SELECT COUNT(*) AS backlog FROM ixl_deliveries WHERE scope_id=? AND destination_id=? "
        "AND status NOT IN ('accepted','published','abandoned')",txt(scope),txt(conn));
    int high=I(settings,"backlog_high");
    if(B(status,"backpressure"))high=W_MIN(high,I(settings,"backlog_low"));
    bool paused=I(jobs,"backlog")>=high;
    if(paused!=B(status,"backpressure"))
        execute(sql,"UPDATE ixl_connections SET backpressure=? WHERE scope_id=? AND connection_id=?",boolean(paused),txt(scope),txt(conn));
    return paused;
}

static J filters(const char *scope,const char *conn,const char *key){
    apiGrant(sql,scope,conn,key,"export");
    J result=arr();
    const char *directions[]={"inbound","inbound","outbound"};
    const char *ops[]={"read","export","export"};
    for(int i=0;i<3;i++){
        J grant=apiGrantRule(sql,scope,conn,key,directions[i],ops[i]);
        w_require(grant,403,"operation-denied");
        if(get(grant,"record_filter"))push(result,get(grant,"record_filter"));
    }
    return result;
}

void w_export(void){
    if(S(health(),"disk","critical"))return;
    begin(sql);
    J row=one(sql,"SELECT e.* FROM ixl_exports e JOIN ixl_objects o USING(object_key) "
        "JOIN ixl_connections c USING(scope_id,connection_id) "
        "JOIN ixl_initial_exports i USING(scope_id,connection_id,object_key,batch_id,request_id) "
        "WHERE e.status='pending' AND o.status='active' AND c.status='active' "
        "ORDER BY e.created_at LIMIT 1 FOR UPDATE SKIP LOCKED");
    if(!row){commit(sql);return;}
    const char *scope=V(row,"scope_id"),*cid=V(row,"connection_id"),*key=V(row,"object_key");
    if(pressure(scope,cid)){commit(sql);return;}
    J rules=filters(scope,cid,key);
    J after=txt(str(at(w_decode(row,"cursor_data"),0)));
    J page;
    if(get(config,"source"))
        page=rows(sql,"SELECT local_key AS _key,data AS _data FROM ixl_source_rows "
            "WHERE scope_id=? AND local_key>? AND object_key=? ORDER BY local_key LIMIT 501 FOR SHARE",txt(scope),after,txt(key));
    else page=rows(sql,fmt("SELECT _key,_data FROM %s WHERE _scope=? AND _key>? ORDER BY _key LIMIT 501 FOR SHARE",
            quote(sql,fmt("ixl_src_%s",key))),txt(scope),after);
    J batch=get(row,"batch_id");
    int count=0;
    for(size_t i=0;i<len(page)&&i<500;i++){
        w_require(running(),503,"paused");
        J item=at(page,i),data=w_decode(item,"_data");
        w_require(S(data,"id",V(item,"_key")),409,"source-key");
        bool allowed=true;
        each(rules,k)if(!apiEvaluate(at(rules,k),data)){allowed=false;break;}
        if(!allowed)continue;
        execute(sql,"INSERT INTO ixl_export_items(batch_id,object_key,local_key,scope_id,connection_id,data) VALUES(?,?,?,?,?,?)",
            batch,txt(key),get(item,"_key"),txt(scope),txt(cid),get(item,"_data"));
        if(mysql_legacy(sql))execute(sql,"INSERT INTO ixl_outbox(event_id,root_event_id,correlation_id,batch_id,"
            "scope_id,object_key,destination_id,local_key,operation,data) VALUES(?,?,?,?,?,?,?,?,'export',?)",
            txt(uuid()),batch,batch,batch,txt(scope),txt(key),txt(cid),get(item,"_key"),get(item,"_data"));
        count++;
    }
    bool more=len(page)>500;
    if(count&&mysql_legacy(sql))sql->wakes|=WAKE_OUTBOX;
    const char *cursor=more?json(A(get(at(page,499),"_key"))):"null";
    w_once(execute(sql,"UPDATE ixl_exports SET cursor_data=?,captured=captured+?,status=? WHERE batch_id=?",
        txt(cursor),integer(count),txt(more?"pending":"completed"),batch));
    if(!more)w_complete(sql,row,O("status",txt("applied"),"batch_id",batch));
    commit(sql);
    publish(scope);
}
