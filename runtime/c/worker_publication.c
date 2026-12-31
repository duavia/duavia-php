#include "worker.h"

J w_grants(J event,J data){
    J list=rows(sql,"SELECT c.connection_id,c.destination,c.channel,c.topic_arn,c.queue_url,"
        "p.direction,p.operation,p.fields,p.record_filter FROM ixl_permissions p JOIN ixl_connections c USING(scope_id,connection_id) "
        "JOIN ixl_scopes s ON c.scope_id=s.scope_id WHERE p.scope_id=? AND p.object_key=? AND c.status='active' AND s.status='active' "
        "AND ((p.direction='inbound' AND p.operation IN ('read','export')) OR (p.direction='outbound' AND p.operation=?)) "
        "AND (c.destination IS NOT NULL OR (c.channel='aws' AND c.topic_arn IS NOT NULL) "
        "OR (c.channel='cloudflare' AND c.queue_url IS NOT NULL)) ORDER BY c.connection_id FOR SHARE",
        get(event,"scope_id"),get(event,"object_key"),get(event,"operation"));
    J targets=obj();
    each(list,i){
        J row=at(list,i);
        if(get(row,"record_filter")&&!apiEvaluate(w_decode(row,"record_filter"),data))continue;
        const char *id=V(row,"connection_id");
        if(!get(targets,id)){
            J acl=O("id",txt(id),"read",arr(),"send",arr(),"export",arr());
            put(targets,id,O("acl",acl,"route",row));
        }
        const char *op=S(row,"direction","outbound")?"send":V(row,"operation");
        put(get(get(targets,id),"acl"),op,w_decode(row,"fields"));
    }
    return targets;
}

J w_fields(J acl,J def,J event){
    J fs=apiIntersection(get(apiOps(def,"read"),"fields"),get(acl,"read"));
    fs=apiIntersection(fs,get(acl,"send"));
    if(S(event,"operation","export")){
        fs=apiIntersection(fs,get(acl,"export"));
        fs=apiIntersection(fs,get(apiOps(def,"export"),"fields"));
    }
    return fs;
}

void w_insert(DB *db,J event,J cid,J endpoint,J body){
    J id=txt(uuid());
    put(body,"delivery_id",id);
    execute(db,"INSERT INTO ixl_deliveries(delivery_id,scope_id,destination_id,object_key,local_key,event_id,"
        "request_id,routed_to,body) VALUES(?,?,?,?,?,?,?,?,?)",id,get(event,"scope_id"),cid,get(event,"object_key"),
        get(event,"local_key"),get(event,"event_id"),get(event,"request_id"),endpoint,txt(json(body)));
    db->wakes|=WAKE_DELIVERY;
}

static void enqueue(J event,J def,J data,J route,J selected){
    const char *scope=V(event,"scope_id"),*cid=V(route,"connection_id"),*key=V(event,"object_key");
    const char *local=V(event,"local_key"),*op=V(event,"operation");
    J endpoint=w_route(route,scope,cid,key,op);
    if(!*V(endpoint,"address"))return;
    J body=obj(),names=apiWords("event_id root_event_id correlation_id object_key operation batch_id");
    each(names,i){
        const char *name=str(at(names,i));
        if(get(event,name))put(body,name,get(event,name));
    }
    if(get(endpoint,"snapshot"))put(body,"_rest",get(endpoint,"snapshot"));
    J protected=obj();
    apiEachObject(get(get(endpoint,"mapping"),"transforms"),name,spec){
        if(S(spec,"op","mask")||S(spec,"op","redact"))put(protected,name,spec);
    }
    J projected=apiProject(sql,scope,cid,def,local,data,selected,true);
    put(body,"data",apiApplyMasks(protected,projected));
    J rule=apiOps(def,op);
    J prev=apiIntersection(selected,apiUnion(get(rule,"expected"),get(rule,"expectedOnChange")));
    if(len(prev)&&get(event,"expected")){
        J old=apiProject(sql,scope,cid,def,local,w_decode(event,"expected"),prev,true);
        if(len(old))put(body,"expected",apiApplyMasks(protected,old));
    }
    w_insert(sql,event,txt(cid),get(endpoint,"address"),body);
}

static void plan_targets(Channel *channel,J event,J def,J data){
    J targets=w_grants(event,data),list=arr();
    apiEachObject(targets,name,target){
        if(channel){push(list,get(target,"acl"));continue;}
        if(S(event,"origin_connection_id",name)||(get(event,"destination_id")&&!S(event,"destination_id",name)))continue;
        J selected=w_fields(get(target,"acl"),def,event);
        if(contains(selected,"id"))enqueue(event,def,data,get(target,"route"),selected);
    }
    if(!channel)return;
    w_send(channel,O("operation",get(event,"operation"),"origin",get(event,"origin_connection_id"),
        "destination",get(event,"destination_id"),"fields",get(apiOps(def,"read"),"fields"),
        "exportFields",apiUnion(NULL,get(apiOps(def,"export"),"fields")),"targets",list));
    while(true){
        J item=w_read(channel,NULL);
        w_require(running(),503,"paused");
        if(S(item,"type","planned"))break;
        const char *cid=V(item,"id");
        J selected=get(item,"fields"),entry=get(targets,cid);
        require(S(item,"type","emit")&&entry&&!S(event,"origin_connection_id",cid)&&
            (!get(event,"destination_id")||S(event,"destination_id",cid))&&contains(selected,"id")&&
            apiSubset(selected,w_fields(get(entry,"acl"),def,event)),"connector-protocol");
        enqueue(event,def,data,get(entry,"route"),selected);
        json_object_object_del(targets,cid);
        w_send(channel,O("ok",boolean(true)));
    }
}

void w_plan(Channel *channel,J cmd){
    begin(sql);
    J event=one(sql,"SELECT * FROM ixl_outbox WHERE event_id=? FOR UPDATE",get(cmd,"id"));
    w_require(event,503,"missing-outbox-event");
    if(get(event,"planned_at")){
        commit(sql);
        if(channel)w_send(channel,O("skip",boolean(true)));
        return;
    }
    J row=one(sql,"SELECT definition FROM ixl_objects WHERE object_key=?",get(event,"object_key"));
    J def=w_decode(row,"definition"),data=w_decode(event,"data");
    w_require(def&&data,409,"outbox-definition");
    plan_targets(channel,event,def,data);
    J pos=apiSelect(cmd,"file pos row");
    w_once(execute(sql,"UPDATE ixl_outbox SET planned_at=UTC_TIMESTAMP(6),cdc_position=? WHERE event_id=?",
        txt(json(pos)),get(cmd,"id")));
    commit(sql);
    publish(V(event,"scope_id"));
    if(channel)w_send(channel,O("ok",boolean(true)));
}
