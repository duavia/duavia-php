#include "admin.h"

void adm_audit(J actor,const char *action,J body,const char *result,const char *corr,J changes){
    const char *label=action;
    J keys=adm_split("delivery_id object_key connection_id credential_id login scope_key connection_key request_id"," ");
    each(keys,i){
        const char *candidate=adm_string(body,str(at(keys,i)));
        if(adm_match(candidate,"[A-Za-z0-9._@+-]{1,128}")){label=candidate;break;}
    }
    execute(sql,"INSERT INTO ixl_audit(scope_id,actor,operation,resource,result,correlation_id,changes) VALUES(?,?,?,?,?,?,?)",
        get(actor,"scope"),get(actor,"login"),txt(action),txt(label),txt(result),txt(corr),adm_serialized(changes));
}

J adm_snapshot(J actor,const char *action,J body,J result){
    J scope=get(actor,"scope"),key=get(body,"object_key"),conn=get(body,"connection_id"),id=get(body,"credential_id");
    if(get(result,"connection_id"))conn=get(result,"connection_id");
    if(get(result,"credential_id"))id=get(result,"credential_id");
    if(adm_in(action,"grant ungrant invite signout enable disable"))
        return rows(sql,"SELECT a.login,a.status,a.invite_until,r.role FROM ixl_admins a JOIN ixl_admin_roles r USING(admin_id) "
            "WHERE r.scope_id=? AND a.login=? ORDER BY r.role",scope,get(body,"login"));
    if(adm_in(action,"connection connectionState")){
        J row=one(sql,"SELECT connection_key,channel,status,relay,topic_arn,queue_url,inbound_queue_url,sns_dlq,sqs_dlq "
            "FROM ixl_connections WHERE scope_id=? AND connection_id=?",scope,conn);
        if(row)put(row,"allowed_ips",rows(sql,"SELECT network FROM ixl_connection_networks WHERE scope_id=? AND connection_id=? "
            "ORDER BY network",scope,conn));
        return row;
    }
    if(adm_in(action,"credential revoke"))return one(sql,"SELECT kind,status,valid_from,revoked_at FROM ixl_credentials "
        "WHERE scope_id=? AND credential_id=?",scope,id);
    if(eq(action,"permission"))return one(sql,"SELECT object_key,operation,direction,fields,masks,record_filter IS NOT NULL AS filtered "
        "FROM ixl_permissions WHERE scope_id=? AND connection_id=? AND object_key=? AND direction=? AND operation=?",
        scope,conn,key,get(body,"direction"),get(body,"operation"));
    if(eq(action,"saveSettings"))return adm_settings();
    if(eq(action,"scope"))return one(sql,"SELECT scope_key,status FROM ixl_scopes WHERE scope_id=?",get(body,"tenant_id"));
    if(adm_in(action,"replay abandon"))return one(sql,"SELECT status,attempt_no,error_code FROM ixl_deliveries WHERE scope_id=? AND delivery_id=?",
        scope,get(body,"delivery_id"));
    if(eq(action,"initialExport"))return one(sql,"SELECT object_key,connection_id,batch_id,request_id FROM ixl_initial_exports "
        "WHERE scope_id=? AND connection_id=? AND object_key=?",scope,conn,key);
    if(eq(action,"businessSave"))return one(sql,"SELECT route_id,mode FROM ixl_business_routes WHERE scope_id=? AND object_key=? AND operation=?",
        scope,key,get(body,"operation"));
    if(adm_in(action,"businessApprove businessReject"))return one(sql,"SELECT request_id,status,decided_by FROM ixl_business_reviews "
        "WHERE scope_id=? AND request_id=?",scope,get(body,"request_id"));
    if(eq(action,"nativeCdcSave"))return one(sql,"SELECT configuration_id,driver FROM ixl_source_cdc WHERE slot=1");
    if(eq(action,"reconciliationStart"))return one(sql,"SELECT run_id,status FROM ixl_reconciliations WHERE scope_id=? AND connection_id=? "
        "AND object_key=?",scope,conn,key);
    if(adm_in(action,"pause resume reconcile"))return O("paused",boolean(exists("paused")),"reconcile",boolean(exists("reconcile")));
    return NULL;
}
