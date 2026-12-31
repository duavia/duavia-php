#include "worker.h"

static J normalize(Mutation *m,J input){
    J result=obj(),all=apiFields(m->def);
    apiEachObject(input,key,value){
        J field=get(all,key);
        const char *target=V(field,"mapping");
        if(*target&&value)put(result,key,txt(apiLocal(dml,m->scope,m->cid,target,str(value),false)));
        else put(result,key,apiNormalized(field,value));
    }
    return result;
}

static bool equivalent(J current,J data){
    apiEachObject(data,key,value){
        if(!has(current,key)||!json_object_equal(value,get(current,key)))return false;
    }
    return true;
}

static J read_current(Mutation *m){
    J current=m->store==dml&&!get(config,"source")?apiRecord(dml,m->scope,m->key,m->local,true):
        source_record(m->store,m->def,m->scope,m->local);
    w_require(current&&apiMatches(sql,m->scope,m->cid,m->key,"inbound",m->op,current),404,"not-found");
    return current;
}

static void preconditions(Mutation *m,J mapped){
    if(eq(m->op,"create")){
        if(mapped)fail(409,"identity-conflict");
        if(*V(m->row,"root_event_id")&&one(dml,"SELECT 1 FROM ixl_causality WHERE scope_id=? AND object_key=? "
            "AND root_event_id=? LIMIT 1 FOR UPDATE",txt(m->scope),txt(m->key),get(m->row,"root_event_id")))
            fail(409,"identity-unresolved");
        return;
    }
    w_require(S(mapped,"status","active"),404,"not-found");
    if(S(m->route,"status","dispatch")){
        m->before=w_decode(m->route,"before_data");
        w_require(S(m->before,"id",m->local)&&apiMatches(sql,m->scope,m->cid,m->key,"inbound",m->op,m->before),
            409,"business-review-changed");
    }else m->before=read_current(m);
    J changed=get(apiOps(m->def,m->op),"expectedOnChange");
    each(changed,i){
        const char *name=str(at(changed,i));
        if(has(m->data,name)&&(!has(m->before,name)||!json_object_equal(get(m->before,name),get(m->data,name))))
            require(has(m->expected,name),fmt("expected-required-%s",name));
    }
    w_require(equivalent(m->before,m->expected),409,"expected-mismatch");
}

static const char *apply(Mutation *m){
    J row=m->row;
    J route=one(dml,"SELECT r.mode,r.target,r.token,r.route_id,a.status,a.before_data,a.route_id AS reviewed "
        "FROM ixl_inbox i LEFT JOIN ixl_business_routes r USING(scope_id,object_key,operation) "
        "LEFT JOIN ixl_business_reviews a USING(scope_id,request_id) WHERE i.request_id=? FOR SHARE",txt(m->request));
    w_require(route,409,"business-request");
    if(S(route,"status","rejected"))fail(403,"business-rejected");
    if(get(route,"status")&&!S(route,"route_id",V(route,"reviewed")))fail(409,"business-route-changed");
    m->route=route;
    m->mode=*V(route,"mode")?V(route,"mode"):"sql";
    J mapped=NULL;
    if(*m->external)mapped=one(dml,"SELECT local_key,status FROM ixl_identity_map WHERE scope_id=? AND connection_id=? "
        "AND object_key=? AND external_id=? FOR UPDATE",txt(m->scope),txt(m->cid),txt(m->key),txt(m->external));
    m->local=V(mapped,"local_key");
    m->data=normalize(m,m->data);
    const char *root_id=V(row,"root_event_id");
    if(*root_id&&*m->local){
        J prior=one(dml,"SELECT operation,effect FROM ixl_causality WHERE scope_id=? AND root_event_id=? "
            "AND object_key=? AND logical_identity=MD5(?) FOR UPDATE",txt(m->scope),txt(root_id),txt(m->key),txt(m->local));
        if(prior){
            J effect=w_decode(prior,"effect");
            w_require(S(prior,"operation",m->op)&&effect&&equivalent(effect,m->data),409,"causal-conflict");
            return m->external;
        }
    }
    m->expected=normalize(m,m->expected);
    preconditions(m,mapped);
    if(w_defer(m))return NULL;
    bool local=m->store==dml&&!get(config,"source")&&!apiIn(m->mode,"rest plugin");
    if(local)execute(dml,"INSERT INTO ixl_write_context(connection_id,scope_id,origin_connection_id,correlation_id,root_event_id)"
        " VALUES(CONNECTION_ID(),?,?,?,?)",txt(m->scope),txt(m->cid),get(row,"correlation_id"),txt(root_id));
    if(apiIn(m->mode,"manual sql"))w_dml(m);
    else w_business(m);
    if(!eq(m->op,"delete"))m->after=read_current(m);
    if(eq(m->op,"create"))m->external=apiExternal(dml,m->scope,m->cid,m->key,m->local,m->external,false);
    if(*root_id){
        J effect=txt(json(m->data));
        execute(dml,"INSERT INTO ixl_causality(scope_id,root_event_id,object_key,logical_identity,request_id,operation,effect) "
            "VALUES(?,?,?,MD5(?),?,?,?) ON DUPLICATE KEY UPDATE request_id=?,operation=?,effect=?",
            txt(m->scope),txt(root_id),txt(m->key),txt(m->local),txt(m->request),txt(m->op),effect,txt(m->request),txt(m->op),effect);
    }
    if(local)execute(dml,"DELETE FROM ixl_write_context WHERE connection_id=CONNECTION_ID()");
    return m->external;
}

const char *w_write(J row,J data,J expected){
    Mutation m={.store=dml,.row=row,.data=data,.expected=expected,.scope=V(row,"scope_id"),.cid=V(row,"connection_id"),
        .key=V(row,"object_key"),.op=V(row,"operation"),.external=V(row,"external_id"),.request=V(row,"request_id")};
    m.def=apiDefinition(sql,m.key);
    J cfg=get(config,"source");
    if(!cfg)return apply(&m);
    w_require(B(cfg,"writes"),403,"source-read-only");
    bool internal=B(cfg,"internal");
    if(!internal){m.store=source_db(cfg);begin(m.store);}
    J saved=internal?NULL:one(m.store,"SELECT payload FROM ixl_receipts WHERE request_id=?",txt(m.request));
    if(saved){
        J receipt=w_decode(saved,"payload");
        m.before=get(receipt,"old");m.after=get(receipt,"new");m.external=V(receipt,"external");
        w_require((m.before||m.after)&&*m.external,409,"source-receipt");
        if(eq(m.op,"create"))apiExternal(dml,m.scope,m.cid,m.key,V(m.after,"id"),m.external,false);
    }else{
        m.external=apply(&m);
        if(!m.external||(!m.before&&!m.after)){
            if(!internal)rollback(m.store);
            return m.external;
        }
        if(!internal){
            J receipt=O("old",m.before,"new",m.after,"external",txt(m.external));
            execute(m.store,"INSERT INTO ixl_receipts(request_id,payload) VALUES(?,?)",txt(m.request),txt(json(receipt)));
        }
    }
    J record=m.before?m.before:m.after;
    J prior=w_previous(dml,m.key,m.scope,V(record,"id"));
    w_change(dml,m.def,m.scope,prior,m.before,NULL,NULL,NULL);
    w_change(dml,m.def,m.scope,m.before,m.after,txt(m.cid),get(row,"root_event_id"),get(row,"correlation_id"));
    if(!internal)commit(m.store);
    return m.external;
}
