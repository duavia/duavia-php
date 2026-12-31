#include "api.h"

static J receipt(J row,const char *id){
    if(get(row,"result"))return apiDecoded(get(row,"result"));
    return O("request_id",txt(id),"status",get(row,"status"));
}

J apiRequestStatus(const char *scope,const char *conn,const char *id){
    J found=one(sql,"SELECT i.result,i.status FROM ixl_inbox i JOIN ixl_permissions p "
        "USING(scope_id,connection_id,object_key,operation) WHERE i.scope_id=? AND i.connection_id=? "
        "AND i.request_id=? AND p.direction='inbound'",txt(scope),txt(conn),txt(id));
    if(!found)fail(404,"not-found");
    return receipt(found,id);
}

J apiEvent(const char *scope,const char *conn,const char *idem,J event){
    require(apiMap(event)&&apiSubset(apiKeys(event),apiWords("event_id root_event_id correlation_id delivery_id object_key operation expected data")),"invalid-document");
    require(apiIs(event,"event_id",idem),"event-id");
    J ids=apiWords("event_id root_event_id correlation_id delivery_id");
    each(ids,i)require(apiID(get(event,str(at(ids,i))),96),"invalid-id");
    const char *key=val(event,"object_key"),*op=val(event,"operation");
    require(apiIn(op,"create update delete"),"event-operation");
    J grant=apiGrant(sql,scope,conn,key,op),read=apiGrantRule(sql,scope,conn,key,"inbound","read");
    J writable=get(grant,"fields"),permitted=apiUnion(writable,get(read,"fields"));
    push(permitted,txt("id"));
    J data=get(event,"data"),changes=obj();
    require(apiID(get(data,"id"),160)&&apiSubset(apiKeys(data),permitted),"invalid-document");
    apiEachObject(data,k,v){
        if(!eq(k,"id")&&!eq(op,"delete")&&contains(writable,k))put(changes,k,v);
    }
    J expected=has(event,"expected")?get(event,"expected"):obj();
    return apiReceive(scope,conn,idem,key,op,get(data,"id"),changes,expected,event);
}

J apiReceive(const char *scope,const char *conn,const char *idem,const char *key,const char *op,J external,J data,J expected,J event){
    require(apiID(txt(idem),192)&&!strchr(idem,',')&&apiID(txt(key),48)&&(!external||apiID(external,160)),"invalid-id");
    if(!running())fail(503,"unavailable");
    J request=txt(token()),s=txt(scope),c=txt(conn),k=txt(key),i=txt(idem),origin=NULL;
    J correlation=event?get(event,"correlation_id"):txt(token());
    if(!sql->active)begin(sql);
    apiCheck(sql,scope,conn,key,op,data,expected);
    if(event){
        J route=one(sql,"SELECT relay FROM ixl_connections WHERE scope_id=? AND connection_id=?",s,c);
        if(yes(get(route,"relay")))origin=get(event,"root_event_id");
    }
    J fingerprint=A(k,txt(op));
    push(fingerprint,external);push(fingerprint,data);push(fingerprint,expected);push(fingerprint,origin);push(fingerprint,event);
    execute(sql,"INSERT INTO ixl_inbox (request_id,scope_id,connection_id,idempotency_key,fingerprint,root_event_id,correlation_id,"
        "object_key,operation,external_id,data,expected) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON DUPLICATE KEY UPDATE request_id=request_id",
        request,s,c,i,txt(json(fingerprint)),origin,correlation,k,txt(op),external,txt(json(data)),txt(json(expected)));
    J row=one(sql,"SELECT request_id,fingerprint,status,result FROM ixl_inbox WHERE scope_id=? AND connection_id=? "
        "AND idempotency_key=? FOR UPDATE",s,c,i);
    if(!json_object_equal(apiDecoded(get(row,"fingerprint")),fingerprint))fail(409,"idempotency-conflict");
    if(apiIs(row,"request_id",str(request))&&eq(op,"create")&&external&&!origin&&
        one(sql,"SELECT 1 FROM ixl_identity_map WHERE scope_id=? AND connection_id=? AND object_key=? AND external_id=?",s,c,k,external)){
        fail(409,"identity-conflict");
    }
    J result=receipt(row,val(row,"request_id"));
    commit(sql);
    publish(scope);
    return result;
}
