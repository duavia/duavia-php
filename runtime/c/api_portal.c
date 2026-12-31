#include "api.h"

static bool historyAllowed(const char *scope,const char *conn,J row){
    const char *key=val(row,"object_key"),*op=val(row,"operation");
    if(get(row,"request_id"))return get(row,"callback")&&apiGrantRule(sql,scope,conn,key,"inbound",val(row,"callback"));
    J data=apiDecoded(get(row,"data"));
    if(!data)return false;
    J def=apiDecoded(get(one(sql,"SELECT definition FROM ixl_objects WHERE object_key=? AND status='active'",txt(key)),"definition"));
    if(!def||!contains(get(apiOps(def,"read"),"fields"),"id"))return false;
    bool exported=eq(op,"export");
    if(exported&&!contains(get(apiOps(def,"export"),"fields"),"id"))return false;
    for(int i=0;i<(exported?3:2);i++){
        J grant=apiGrantRule(sql,scope,conn,key,i==1?"outbound":"inbound",i==0?"read":op);
        J rule=get(grant,"record_filter");
        if(!contains(get(grant,"fields"),"id")||(rule&&!apiEvaluate(rule,data))||(i==0&&!apiOwner(def,rule)))return false;
    }
    return true;
}

static J history(const char *scope,const char *conn,J page){
    int limit=(int)num(get(page,"limit"));
    if(limit>50)limit=50;
    require(limit>0,"invalid-limit");
    J context=txt("portal/history"),cursor=apiCursor(scope,conn,context,get(page,"cursor"));
    J params=A(txt(scope),txt(conn));
    if(cursor)push(params,cursor);
    push(params,integer(limit+1));
    J result=query_args(sql,fmt("SELECT d.delivery_id,d.object_key,d.event_id,d.request_id,d.status,d.attempt_no,"
        "d.created_at,d.updated_at,d.cdc_order,o.operation,o.data,i.operation AS callback FROM ixl_deliveries d "
        "LEFT JOIN ixl_outbox o ON o.scope_id=d.scope_id AND o.event_id=d.event_id "
        "LEFT JOIN ixl_inbox i ON i.scope_id=d.scope_id AND i.connection_id=d.destination_id AND i.request_id=d.request_id "
        "WHERE d.scope_id=? AND d.destination_id=? %s ORDER BY d.cdc_order DESC LIMIT ?",cursor?"AND d.cdc_order<?":""),params);
    J items=arr(),next=NULL;
    if(len(result)>(size_t)limit)next=apiNext(scope,conn,context,get(at(result,limit-1),"cdc_order"));
    each(result,i){
        if(i>=(size_t)limit)break;
        J row=at(result,i);
        if(!historyAllowed(scope,conn,row))continue;
        J item=apiSelect(row,"delivery_id object_key event_id request_id status attempt_no operation");
        if(get(row,"callback"))put(item,"operation",get(row,"callback"));
        for(int n=0;n<2;n++){
            const char *key=n?"updated_at":"created_at";
            char *date=fmt("%sZ",val(row,key));
            if(strlen(date)>10)date[10]='T';
            put(item,key,txt(date));
        }
        push(items,item);
    }
    return O("items",items,"next_cursor",next);
}

static J sandbox(const char *scope,const char *conn,J tools,J item){
    const char *name=val(item,"name");
    J tool=get(tools,name),args=has(item,"arguments")?get(item,"arguments"):obj();
    if(!tool||!apiMap(args)||!apiSchemaValidate(get(tool,"inputSchema"),args)){
        return O("allowed",boolean(false),"conflict",boolean(false),"fields",arr(),"code",txt(tool?"invalid-arguments":"denied"));
    }
    char *key=copy(name),*op=strchr(key,'.');
    require(op!=NULL,"invalid-arguments");
    *op++=0;
    J body=apiSelect(args,"external_id data expected filters");
    put(body,"object_key",txt(key));
    put(body,"operation",txt(apiIn(op,"one list")?"read":op));
    return preview(scope,conn,body);
}

J apiPortal(const char *scope,const char *conn,const char *action,J payload){
    if(eq(action,"history"))return history(scope,conn,payload);
    J spec=apiContract(scope,conn);
    if(eq(action,"sdk"))return apiSDK(spec,str(payload));
    J tools=apiTools(spec,true),result=arr();
    if(eq(action,"operations")){
        J keys=apiKeys(tools);
        each(keys,i)push(result,get(tools,str(at(keys,i))));
        return result;
    }
    if(eq(action,"sandbox")){
        require(apiMap(payload)&&apiSubset(apiKeys(payload),apiWords("name arguments")),"invalid-document");
        return sandbox(scope,conn,tools,payload);
    }
    if(eq(action,"tests")){
        J cases=get(payload,"cases");
        require(len(payload)==1&&apiArray(cases)&&len(cases)>0&&len(cases)<=20,"invalid-cases");
        each(cases,i){
            J item=at(cases,i);
            require(apiSubset(apiKeys(item),apiWords("name arguments expect"))&&apiIn(val(item,"expect"),"allowed denied conflict"),"invalid-expectation");
            J r=sandbox(scope,conn,tools,item);
            const char *actual=yes(get(r,"conflict"))?"conflict":yes(get(r,"allowed"))?"allowed":"denied";
            push(result,O("actual",txt(actual),"passed",boolean(apiIs(item,"expect",actual)),"code",get(r,"code")));
        }
        return O("results",result);
    }
    fail(404,"not-found");
}
