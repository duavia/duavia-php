#include "runtime.h"
#include "partner.h"
#include <sys/file.h>
static J object_state(J actor,J body){
    adm_role(actor,"Operator",true);
    J key=get(body,"object_key");
    J row=one(sql,"SELECT status FROM ixl_ddl_steps WHERE object_key=? ORDER BY started_at DESC,step_no DESC LIMIT 1",key);
    if(row&&!apiIs(row,"status","applied"))fail(409,"incomplete-ddl");
    adm_affected(execute(sql,"UPDATE ixl_objects SET status=? WHERE object_key=? AND definition IS NOT NULL AND status IN ('paused','active')",
        txt(yes(get(body,"active"))?"active":"paused"),key));
    return obj();
}
static bool same_contract(J compiled,J draft){
    if(!apiMap(compiled)||!apiMap(draft))return false;
    J d=clone(compiled);
    json_object_object_del(d,"execution");
    json_object_object_del(draft,"execution");
    return json_object_equal(d,draft);
}
static J edit(J actor,const char *action,J body){
    if(eq(action,"objectState"))return object_state(actor,body);
    adm_role(actor,"Admin",true);
    if(apiIn(action,"aiSettings aiSuggest"))return provider(action,body);
    if(apiIn(action,"partnerPlan partnerApply integrationPlan integrationApply"))return partner(actor,action,body);
    DB *db=connect_db(config,adm_login(body));
    J source=get(config,"source"),metadata=source?source_catalog(source,false):catalog(db);
    if(eq(action,"refreshSchema")){
        save("metadata",seal(json(metadata)));
        return metadata;
    }
    const char *key=adm_string(body,"object_key");
    require(valid_key(key),"object-key");
    J item=one(db,"SELECT draft FROM ixl_objects WHERE object_key=? AND draft IS NOT NULL",txt(key));
    if(!item)fail(409,"draft");
    J def=get(body,"compiledObject");
    if(!apiIs(def,"key",key)||!same_contract(def,adm_decoded(item,"draft")))fail(409,"planChanged");
    J plan=plan_object(db,metadata,def),preview=get(plan,"preview");
    const char *name=fmt("review-%s",key);
    J binding=O("preview",preview,"admin",get(actor,"admin"),"schema",get(plan,"schema"));
    if(eq(action,"plan")){
        save(name,seal(json(binding)));
        return preview;
    }
    if(!eq(action,"apply")||!exists(name)||!apiBool(get(body,"confirmed"))||!yes(get(body,"confirmed")))fail(409,"review-required");
    if(!json_object_equal(decode(unseal(load(name))),binding)||!json_object_equal(get(body,"plan"),preview))fail(409,"planChanged");
    prepare_object(db,plan,false);
    begin(db);
    activate_object(db,plan,false);
    commit(db);
    erase(name);
    return obj();
}
J designer(J actor,const char *action,J body){
    if(apiIn(action,"simulationOptions simulationRun")){
        adm_role(actor,"Admin",false);
        return simulate(actor,action,body);
    }
    file_lock("coordinator-editor.lock",LOCK_EX);
    jmp_buf h,*prev=handler;
    handler=&h;
    if(setjmp(h)){
        handler=prev;
        rollback(sql);
        adm_audit(actor,action,body,"denied",token(),NULL);
        publish(val(actor,"scope"));
        fail(error_status,error_code);
    }
    J result=edit(actor,action,body);
    handler=prev;
    adm_audit(actor,action,body,"ok",token(),NULL);
    publish(val(actor,"scope"));
    return result;
}
