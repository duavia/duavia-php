#include "worker.h"

static J ordered(J v){
    if(apiArray(v)){
        J out=arr();
        each(v,i)push(out,ordered(at(v,i)));
        return out;
    }
    if(apiMap(v)){
        J out=obj(),names=apiKeys(v);
        each(names,i){
            const char *name=str(at(names,i));
            put(out,name,ordered(get(v,name)));
        }
        return out;
    }
    return v;
}

const char *w_digest(J data){
    const char *raw=json(ordered(data));
    return md5hex(raw,strlen(raw));
}

J w_route(J route,const char *scope,const char *cid,const char *key,const char *op){
    const char *url=V(route,"destination");
    J mapping=NULL,snapshot=NULL;
    bool allow=true;
    if(S(route,"channel","network")){
        if(!eq(url,NETWORK_MARKER)||!apiIn(op,"create update delete"))return NULL;
        allow=false;
    }else if(eq(url,NETWORK_MARKER))return NULL;
    else if(S(route,"channel","cloudflare")){
        J info=A(get(route,"queue_url"));
        push(info,get(route,"destination"));
        url=fmt("cloudflare:%s",w_digest(info));
        allow=get(route,"destination")!=NULL;
    }else if(S(route,"channel","aws")&&(get(route,"topic_arn")||get(route,"queue_url"))){
        J info=arr();
        push(info,get(route,"topic_arn"));push(info,get(route,"queue_url"));push(info,get(route,"destination"));
        url=copy(json(info));
        allow=get(route,"queue_url")!=NULL;
    }
    if(allow){
        mapping=apiMapping(sql,scope,cid,key,"outbound",op);
        if(!mapping){
            J exists=one(sql,"SELECT 1 FROM ixl_rest_mappings WHERE scope_id=? AND connection_id=? "
                "AND object_key=? AND direction='outbound' LIMIT 1",txt(scope),txt(cid),txt(key));
            if(exists)return NULL;
        }else{
            J saved=clone(mapping);
            json_object_object_del(saved,"compiled");
            snapshot=O("route",txt(url),"mapping",saved);
            url=fmt("rest:%s",w_digest(snapshot));
            json_object_object_del(saved,"schema");
        }
    }
    J masks=apiMasks(sql,scope,cid,key);
    if(*url&&len(masks))url=fmt("masked:%s",w_digest(A(txt(url),masks)));
    return O("address",txt(url),"mapping",mapping,"snapshot",snapshot);
}

J w_permit(J job){
    const char *scope=V(job,"scope_id"),*cid=V(job,"destination_id"),*key=V(job,"object_key");
    J target=one(sql,"SELECT c.* FROM ixl_connections c JOIN ixl_scopes s USING(scope_id) "
        "WHERE c.scope_id=? AND c.connection_id=? AND c.status='active' AND s.status='active'",txt(scope),txt(cid));
    if(!target||!running())return NULL;
    if(get(job,"request_id")){
        if(S(target,"channel","network")||!S(target,"callback",V(job,"routed_to")))return NULL;
        J request=one(sql,"SELECT operation FROM ixl_inbox WHERE request_id=? AND scope_id=? "
            "AND connection_id=? AND status IN ('applied','conflict','rejected')",get(job,"request_id"),txt(scope),txt(cid));
        if(!request||!apiGrantRule(sql,scope,cid,key,"inbound",V(request,"operation")))return NULL;
        return target;
    }
    J event=one(sql,"SELECT * FROM ixl_outbox WHERE event_id=? AND scope_id=? AND object_key=?",
        get(job,"event_id"),txt(scope),txt(key));
    if(!event||S(event,"origin_connection_id",cid)||(get(event,"destination_id")&&!S(event,"destination_id",cid)))return NULL;
    J body=w_decode(job,"body"),data=w_decode(event,"data"),def=apiDefinition(sql,key);
    J candidate=get(w_grants(event,data),cid);
    if(!candidate)return NULL;
    J allowed=w_fields(get(candidate,"acl"),def,event);
    if(!contains(allowed,"id")||!S(body,"operation",V(event,"operation"))||
        !apiSubset(apiKeys(get(body,"data")),allowed)||!apiSubset(apiKeys(get(body,"expected")),allowed))return NULL;
    J endpoint=w_route(target,scope,cid,key,V(event,"operation"));
    if(!endpoint||!S(endpoint,"address",V(job,"routed_to"))||
        !json_object_equal(get(endpoint,"snapshot"),get(body,"_rest")))return NULL;
    put(target,"mapping",get(endpoint,"mapping"));
    return target;
}

J worker_secret(J route,const char *kind){
    J item=one(sql,"SELECT credential_id,material FROM ixl_credentials WHERE scope_id=? AND connection_id=? "
        "AND kind=? AND status='active' AND revoked_at IS NULL AND valid_from<=UTC_TIMESTAMP(6) "
        "AND (expires_at IS NULL OR expires_at>UTC_TIMESTAMP(6)) ORDER BY valid_from DESC,credential_id LIMIT 1",
        get(route,"scope_id"),get(route,"connection_id"),txt(kind));
    return item?O("id",get(item,"credential_id"),"value",txt(unseal(V(item,"material")))):NULL;
}

J w_public(J body){
    J result=clone(body);
    if(result)json_object_object_del(result,"_rest");
    return result;
}
