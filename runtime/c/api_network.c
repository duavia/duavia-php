#include "api.h"

static J describe(J grants,size_t start,size_t end){
    J first=at(grants,start),def=apiDecoded(get(first,"definition")),public=arr();
    if(!def||!apiIs(def,"key",val(first,"object_key")))return NULL;
    J specs=get(def,"fields");
    each(specs,i){
        J field=at(specs,i);
        if(!yes(get(field,"internal")))push(public,get(field,"key"));
    }
    J inbound=obj(),outbound=obj(),send=obj(),visible=obj(),fields=arr();
    for(size_t i=start;i<end;i++){
        J row=at(grants,i);
        const char *op=val(row,"operation");
        J allowed=apiIntersection(apiDecoded(get(row,"fields")),public);
        if(apiIs(row,"direction","inbound")){
            J model=apiOps(def,op);
            if(!model)continue;
            allowed=apiIntersection(get(model,"fields"),allowed);
            if(eq(op,"read")){
                if(!len(allowed)||!apiOwner(def,apiDecoded(get(row,"record_filter"))))continue;
            }else if(!yes(get(def,"writesConfirmed")))continue;
            put(inbound,op,allowed);
            each(allowed,n)put(visible,str(at(allowed,n)),boolean(true));
        }else if(apiIs(row,"direction","outbound")&&apiIn(op,"create update delete"))put(send,op,allowed);
    }
    apiEachObject(send,name,names){
        J allowed=apiIntersection(get(inbound,"read"),names);
        if(contains(allowed,"id"))put(outbound,name,allowed);
    }
    if(!len(inbound)&&!len(outbound))return NULL;
    each(specs,i){
        J field=at(specs,i);
        if(has(visible,val(field,"key")))push(fields,O("key",get(field,"key"),"type",txt(val(field,"type"))));
    }
    return O("key",get(def,"key"),"fields",fields,"inbound",inbound,"outbound",outbound);
}

static J contract(J scope,J conn,J route){
    J grants=rows(sql,"SELECT p.object_key,p.direction,p.operation,p.fields,p.record_filter,o.definition "
        "FROM ixl_permissions p JOIN ixl_objects o USING(object_key) WHERE p.scope_id=? AND p.connection_id=? "
        "AND o.status='active' AND o.definition IS NOT NULL AND p.operation IN ('read','create','update','delete') "
        "ORDER BY p.object_key,p.direction,p.operation",scope,conn);
    J objects=arr();
    for(size_t start=0;start<len(grants);){
        size_t end=start+1;
        const char *key=val(at(grants,start),"object_key");
        while(end<len(grants)&&apiIs(at(grants,end),"object_key",key))end++;
        J object=describe(grants,start,end);
        if(object)push(objects,object);
        start=end;
    }
    return O("name",get(route,"connection_key"),"objects",objects);
}

J networkJob(const char *command,J args){
    J scope=at(args,0),conn=at(args,1);
    begin(sql);
    J route=one(sql,"SELECT c.connection_key FROM ixl_connections c JOIN ixl_scopes s USING(scope_id) "
        "WHERE c.scope_id=? AND c.connection_id=? AND c.status='active' AND s.status='active' "
        "AND c.channel='network' AND c.destination=? AND c.callback IS NULL FOR SHARE",scope,conn,txt(NETWORK_MARKER));
    if(!route||one(sql,"SELECT 1 FROM ixl_connection_networks WHERE scope_id=? AND connection_id=? LIMIT 1 FOR SHARE",
                   scope,conn))fail(403,"denied");
    if(eq(command,"networkEvent"))return apiEvent(str(scope),str(conn),str(at(args,2)),at(args,3));
    J result;
    if(eq(command,"networkContract"))result=contract(scope,conn,route);
    else{
        execute(sql,"UPDATE ixl_deliveries SET next_attempt_at=UTC_TIMESTAMP(6) WHERE scope_id=? AND destination_id=? "
            "AND status='retry' AND error_code='network-offline'",scope,conn);
        sql->wakes|=WAKE_DELIVERY;
        result=obj();
    }
    commit(sql);
    return result;
}
