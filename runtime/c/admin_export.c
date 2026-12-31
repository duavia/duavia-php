#include "admin.h"
#include "api.h"

static void allow_export(J scope,J id,J key){
    if(one(sql,"SELECT 1 FROM ixl_connections WHERE scope_id=? AND connection_id=? AND channel='network' FOR SHARE",scope,id))
        fail(403,"denied");
    J access=apiGrant(sql,str(scope),str(id),str(key),"export");
    if(!one(sql,"SELECT 1 FROM ixl_rest_mappings WHERE scope_id=? AND connection_id=? AND object_key=? "
        "AND direction='outbound' LIMIT 1",scope,id,key))return;
    J mapping=apiMapping(sql,str(scope),str(id),str(key),"outbound","export");
    if(!mapping||!apiSubset(adm_keys(get(mapping,"fields")),get(access,"fields")))fail(403,"export-mapping");
}

static bool export_available(J scope,J row){
    jmp_buf h,*old=handler;
    handler=&h;
    if(setjmp(h)){
        handler=old;
        if(error_status==403||error_status==404)return false;
        fail(error_status,error_code);
    }
    allow_export(scope,get(row,"connection_id"),get(row,"object_key"));
    handler=old;
    return true;
}

J adm_export(J actor,const char *action,J body){
    J scope=get(actor,"scope");
    if(eq(action,"initialOptions")){
        J pairs=rows(sql,"SELECT p.connection_id,c.connection_key,p.object_key FROM ixl_permissions p "
            "JOIN ixl_connections c USING(scope_id,connection_id) LEFT JOIN ixl_initial_exports i USING(scope_id,connection_id,object_key) "
            "WHERE p.scope_id=? AND c.status='active' AND p.direction='inbound' AND p.operation='export' "
            "AND i.batch_id IS NULL ORDER BY c.connection_key,p.object_key",scope),items=arr();
        each(pairs,i){
            J row=at(pairs,i);
            if(export_available(scope,row))push(items,row);
        }
        return O("items",items);
    }
    J id=get(body,"connection_id"),key=get(body,"object_key");
    require(len(body)==2&&adm_id(id,96)&&adm_id(key,48),"invalid-document");
    if(!running())fail(503,"unavailable");
    allow_export(scope,id,key);
    J batch=txt(token()),request=txt(token());
    J result=O("batch_id",batch,"request_id",request,"status",txt("pending"));
    const char *suffix="(scope_id,connection_id,object_key,batch_id,request_id) VALUES(?,?,?,?,?)";
    J args=A(scope,id,key,batch,request);
    exec_args(sql,fmt("INSERT INTO ixl_initial_exports%s",suffix),args);
    J fingerprint=txt(fmt("[%s,\"export\",null,{},{},null,null]",json(key)));
    execute(sql,"INSERT INTO ixl_inbox (request_id,scope_id,connection_id,idempotency_key,fingerprint,correlation_id,"
        "object_key,operation,data,expected,result) VALUES(?,?,?,?,?,?,?,'export','{}','{}',?)",
        request,scope,id,txt(token()),fingerprint,txt(token()),key,adm_serialized(result));
    exec_args(sql,fmt("INSERT INTO ixl_exports%s",suffix),args);
    return result;
}
