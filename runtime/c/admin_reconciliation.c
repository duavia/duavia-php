#include "admin.h"
#include "worker.h"
#include "partner.h"

#define SUMMARY "SELECT r.run_id,r.connection_id,r.object_key,r.path,r.status,r.issue,r.created_at,r.updated_at," \
    "r.partner_count,r.local_count,r.equal_count,r.changed_count,c.connection_key"
#define RUNS " FROM ixl_reconciliations r JOIN ixl_connections c USING(scope_id,connection_id) WHERE r.scope_id=?"

J adm_contract(J scope,J id,J key){
    J access=apiGrant(sql,str(scope),str(id),str(key),"read");
    J def=get(access,"definition"),allowed=get(access,"fields"),properties=get(def,"fields"),visible=arr();
    each(properties,i){
        J f=at(properties,i);
        if(!yes(get(f,"internal"))&&contains(allowed,val(f,"key")))push(visible,get(f,"key"));
    }
    require(contains(visible,"id"),"fields-denied");
    adm_sorted(visible);
    J row=one(sql,"SELECT destination FROM ixl_connections WHERE scope_id=? AND connection_id=? "
        "AND channel='https' AND status='active'",scope,id);
    const char *base=partner_base(val(row,"destination"));
    J rule=apiGrantRule(sql,str(scope),str(id),str(key),"inbound","read");
    if(!rule)fail(403,"denied");
    J fingerprint=A(def);
    push(fingerprint,get(rule,"record_filter"));
    push(fingerprint,visible);
    push(fingerprint,get(rule,"masks"));
    push(fingerprint,txt(base));
    return O("definition",def,"fields",visible,"base",txt(base),"contract",txt(w_digest(fingerprint)));
}

static J options(J scope){
    J available=rows(sql,"SELECT p.connection_id,p.object_key,c.connection_key,c.destination,p.fields "
        "FROM ixl_permissions p JOIN ixl_connections c USING(scope_id,connection_id) JOIN ixl_objects o USING(object_key) "
        "WHERE p.scope_id=? AND p.direction='inbound' AND p.operation='read' AND c.status='active' "
        "AND c.channel='https' AND c.destination IS NOT NULL AND o.status='active' ORDER BY c.connection_key,p.object_key",scope);
    J pairs=arr();
    each(available,i){
        J row=at(available,i);
        if(contains(adm_decoded(row,"fields"),"id")){
            json_object_object_del(row,"fields");
            push(pairs,row);
        }
    }
    return O("pairs",pairs,"runs",rows(sql,SUMMARY RUNS " ORDER BY r.created_at DESC,r.run_id",scope));
}

static J start(J scope,J body){
    J id=get(body,"connection_id"),key=get(body,"object_key"),path=get(body,"path");
    require(len(body)==3&&apiID(id,96)&&apiID(key,48)&&apiID(path,1024),"invalid-document");
    partner_path(str(path),false);
    if(!running()||apiIs(health(),"disk","critical"))fail(503,"unavailable");
    J access=adm_contract(scope,id,key);
    require(worker_secret(O("scope_id",scope,"connection_id",id),"outbound")!=NULL,"outbound-credential");
    J prev=one(sql,"SELECT run_id,status FROM ixl_reconciliations WHERE scope_id=? AND connection_id=? "
        "AND object_key=? FOR UPDATE",scope,id,key);
    if(prev){
        if(adm_in(val(prev,"status"),"partner local"))fail(409,"conflict");
        execute(sql,"DELETE FROM ixl_reconciliations WHERE run_id=?",get(prev,"run_id"));
    }
    J run=txt(token());
    execute(sql,"INSERT INTO ixl_reconciliations(run_id,scope_id,connection_id,object_key,path,contract,status) "
        "VALUES(?,?,?,?,?,?,'partner')",run,scope,id,key,path,get(access,"contract"));
    return O("run_id",run,"connection_id",id);
}

static J proposal(J scope,J run,J alias,J access){
    require(apiID(alias,160),"invalid-id");
    if(!running())fail(503,"unavailable");
    J diff=one(sql,"SELECT reason,changed_fields FROM ixl_reconciliation_rows WHERE run_id=? AND external_id=?",get(run,"run_id"),alias);
    if(!adm_in(val(diff,"reason"),"different partnerMissing"))fail(404,"not-found");
    J allowed=get(access,"fields");
    if(apiIs(diff,"reason","different"))allowed=apiIntersection(allowed,adm_decoded(diff,"changed_fields"));
    J data=apiRead(sql,str(scope),val(run,"connection_id"),val(run,"object_key"),get(access,"definition"),allowed,str(alias));
    J values=obj();
    apiEachObject(data,key,value){put(values,key,txt(json(value)));}
    return O("proposal",values);
}

static J results(J scope,J body){
    J id=get(body,"run_id"),after=get(body,"after");
    require(apiSubset(apiKeys(body),apiWords("run_id after external_id"))&&apiID(id,96)&&(!after||apiID(after,160)),"invalid-document");
    J run=one(sql,SUMMARY ",r.contract" RUNS " AND r.run_id=?",scope,id);
    if(!run)fail(404,"not-found");
    J items=arr();
    if(apiIs(run,"status","completed")){
        J access=adm_contract(scope,get(run,"connection_id"),get(run,"object_key"));
        require(eq(val(access,"contract"),val(run,"contract")),"reconciliation-changed");
        if(has(body,"external_id"))return proposal(scope,run,get(body,"external_id"),access);
        items=rows(sql,"SELECT external_id,reason,changed_fields FROM ixl_reconciliation_rows "
            "WHERE run_id=? AND external_id>? ORDER BY external_id LIMIT 31",id,after?after:txt(""));
        each(items,i){
            J row=at(items,i),changed=adm_decoded(row,"changed_fields");
            put(row,"changed_fields",changed?changed:arr());
        }
    }
    json_object_object_del(run,"contract");
    bool more=len(items)>30;
    if(more)json_object_array_del_idx(items,30,1);
    return O("run",run,"rows",items,"more",boolean(more));
}

J adm_reconcile(J actor,const char *action,J body){
    J scope=get(actor,"scope");
    if(eq(action,"reconciliationOptions"))return options(scope);
    if(eq(action,"reconciliationStart"))return start(scope,body);
    begin(sql);
    J result=results(scope,body);
    commit(sql);
    return result;
}
