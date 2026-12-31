#include "admin.h"

void adm_role(J actor,const char *role,bool global){
    J roles=get(actor,"roles");
    if((global&&!eq(val(actor,"scope"),"default"))||(!contains(roles,"Admin")&&!contains(roles,role)))fail(403,"permission");
}

static J change(J actor,const char *action,J body){
    if(adm_in(action,"grant ungrant invite signout enable disable scope"))return adm_accounts(actor,action,body);
    if(adm_in(action,"pause resume reconcile")){
        require(json_object_is_type(get(body,"confirmed"),json_type_boolean)&&yes(get(body,"confirmed")),"confirm");
        adm_control(action);
        return obj();
    }
    if(eq(action,"connection"))return adm_connection(actor,body);
    if(eq(action,"credential"))return adm_credential(actor,body);
    if(eq(action,"permission"))return adm_permission(actor,body);
    if(eq(action,"identity"))return adm_identity(actor,body);
    if(adm_in(action,"saveSettings connectionState revoke replay abandon"))return adm_operate(actor,action,body);
    if(eq(action,"initialExport"))return adm_export(actor,action,body);
    if(adm_in(action,"businessSave businessApprove businessReject"))return adm_business(actor,action,body);
    if(eq(action,"nativeCdcSave"))return adm_cdc(action,body);
    if(eq(action,"reconciliationStart"))return adm_reconcile(actor,action,body);
    fail(404,"action");
}

static J mutate(J actor,const char *action,J body){
    const char *corr=token();
    jmp_buf h,*old=handler;
    begin(sql);
    handler=&h;
    if(setjmp(h)){
        handler=old;
        int code=error_status;
        const char *issue=copy(error_code);
        rollback(sql);
        adm_audit(actor,action,body,"denied",corr,NULL);
        publish(val(actor,"scope"));
        fail(code,issue);
    }
    if(eq(action,"identity"))adm_role(actor,"Designer",false);
    else if(adm_in(action,"abandon replay"))adm_role(actor,"Operator",false);
    else if(adm_in(action,"pause resume reconcile"))adm_role(actor,"Operator",true);
    else adm_role(actor,"Admin",adm_in(action,"scope saveSettings enable disable nativeCdcSave"));
    J before=adm_snapshot(actor,action,body,NULL);
    J result=change(actor,action,body);
    J after=adm_snapshot(actor,action,body,result);
    J changes=json_object_equal(before,after)?NULL:O("before",before,"after",after);
    adm_audit(actor,action,body,"ok",corr,changes);
    if(adm_in(action,"replay abandon connectionState"))sql->wakes|=WAKE_DELIVERY;
    commit(sql);
    handler=old;
    publish(val(actor,"scope"));
    return result;
}

J admin(J actor,const char *action,J body){
    J scope=get(actor,"scope");
    if(!*str(scope)||!*val(actor,"admin")||!len(get(actor,"roles")))fail(403,"permission");
    if(adm_in(action,"preferences prefer settings"))return adm_options(actor,action,body);
    if(eq(action,"catalog"))return adm_features(actor,action,body);
    if(eq(action,"list"))return adm_list(actor,body);
    if(eq(action,"attempts"))return rows(sql,"SELECT a.attempt_no,a.started_at,a.finished_at,a.status,a.http_status,a.error_code "
        "FROM ixl_delivery_attempts a JOIN ixl_deliveries d ON d.delivery_id=a.delivery_id "
        "WHERE d.scope_id=? AND d.delivery_id=? ORDER BY a.attempt_no DESC",scope,get(body,"delivery_id"));
    if(adm_in(action,"initialOptions restMappings restProfile businessList nativeCdcStatus reconciliationOptions reconciliationResults impactOptions impactRun")){
        adm_role(actor,"Admin",adm_in(action,"nativeCdcStatus impactOptions impactRun"));
        if(adm_in(action,"impactOptions impactRun"))return adm_impact(actor,action,body);
        if(eq(action,"initialOptions"))return adm_export(actor,action,body);
        if(adm_in(action,"restMappings restProfile"))return adm_features(actor,action,body);
        if(eq(action,"businessList"))return adm_business(actor,action,body);
        if(eq(action,"nativeCdcStatus"))return adm_cdc(action,body);
        return adm_reconcile(actor,action,body);
    }
    return mutate(actor,action,body);
}
