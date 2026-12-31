#include "admin.h"

static J defaults(void){
    return O("max_attempts",integer(8),"connect_seconds",integer(5),"timeout_seconds",integer(30),
        "lease_seconds",integer(90),"retry_seconds",integer(5),"retry_cap_seconds",integer(900),
        "parallel_deliveries",integer(8),"replay_days",integer(30),"dedup_days",integer(90),"audit_days",integer(365),
        "backlog_high",integer(10000),"backlog_low",integer(5000),"api_requests_per_ip",integer(0));
}

J adm_settings(void){
    J items=rows(sql,"SELECT setting_key,setting_value FROM ixl_settings"),result=defaults();
    each(items,i){
        const char *key=val(at(items,i),"setting_key");
        if(has(result,key))put(result,key,integer(num(get(at(items,i),"setting_value"))));
    }
    return result;
}

static void save_settings(J body){
    J keys=adm_keys(defaults());
    each(keys,i){
        const char *key=str(at(keys,i));
        require(adm_num(get(body,key),eq(key,"api_requests_per_ip")?0:1,INT32_MAX),"invalid");
    }
    require(num(get(body,"backlog_high"))>num(get(body,"backlog_low"))&&num(get(body,"dedup_days"))>=90&&
        num(get(body,"dedup_days"))>=num(get(body,"replay_days"))&&num(get(body,"timeout_seconds"))<=60&&
        num(get(body,"lease_seconds"))>=60+num(get(body,"timeout_seconds"))&&num(get(body,"parallel_deliveries"))<=32&&
        num(get(body,"retry_seconds"))<=num(get(body,"retry_cap_seconds")),"invalid");
    each(keys,i)execute(sql,"INSERT INTO ixl_settings(setting_key,setting_value) VALUES(?,?) AS fresh "
        "ON DUPLICATE KEY UPDATE setting_value=fresh.setting_value",at(keys,i),get(body,str(at(keys,i))));
}

J adm_options(J actor,const char *action,J body){
    if(eq(action,"settings"))return adm_settings();
    J scope=get(actor,"scope"),id=get(actor,"admin");
    if(eq(action,"prefer")){
        J settings=get(body,"settings");
        require(adm_match(adm_string(body,"view"),"[a-zA-Z]{1,64}")&&json_object_is_type(settings,json_type_object)&&
            strlen(json(settings))<=32000,"preferences");
        execute(sql,"INSERT INTO ixl_preferences(scope_id,admin_id,view_key,settings) VALUES(?,?,?,?) AS fresh "
            "ON DUPLICATE KEY UPDATE settings=fresh.settings",scope,id,get(body,"view"),adm_serialized(settings));
        return obj();
    }
    J data=rows(sql,"SELECT view_key,settings FROM ixl_preferences WHERE scope_id=? AND admin_id=?",scope,id),result=obj();
    each(data,i)put(result,val(at(data,i),"view_key"),adm_decoded(at(data,i),"settings"));
    return result;
}

J adm_operate(J actor,const char *action,J body){
    J scope=get(actor,"scope");
    if(eq(action,"saveSettings"))save_settings(body);
    else if(eq(action,"revoke"))adm_affected(execute(sql,"UPDATE ixl_credentials SET revoked_at=UTC_TIMESTAMP(6),status='revoked' "
        "WHERE scope_id=? AND credential_id=? AND status='active'",scope,get(body,"credential_id")));
    else if(eq(action,"connectionState"))adm_affected(execute(sql,"UPDATE ixl_connections SET status=? WHERE scope_id=? AND connection_id=?",
        txt(yes(get(body,"active"))?"active":"suspended"),scope,get(body,"connection_id")));
    else if(eq(action,"abandon")){
        J reason=get(body,"reason");
        require(adm_id(reason,200)&&strspn(str(reason)," ")<strlen(str(reason)),"reason");
        adm_affected(execute(sql,"UPDATE ixl_deliveries SET status='abandoned',error_code=? WHERE scope_id=? AND delivery_id=? "
            "AND status IN ('failed','blocked','retry')",reason,scope,get(body,"delivery_id")));
    }else{
        J days=integer(-num(get(adm_settings(),"replay_days")));
        adm_affected(execute(sql,"UPDATE ixl_deliveries SET status='retry',next_attempt_at=UTC_TIMESTAMP(6),error_code=NULL "
            "WHERE scope_id=? AND delivery_id=? AND status IN ('failed','blocked','accepted','abandoned','published') "
            "AND created_at>=TIMESTAMPADD(DAY,?,UTC_TIMESTAMP(6))",scope,get(body,"delivery_id"),days));
    }
    return obj();
}
