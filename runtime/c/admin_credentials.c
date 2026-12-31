#include "admin.h"
#include "vault.h"

J adm_resolve(J actor,J body){
    J id=get(body,"connection_id");
    if(!one(sql,"SELECT connection_id FROM ixl_connections WHERE scope_id=? AND connection_id=?",get(actor,"scope"),id))fail(404,"connection");
    return id;
}

void adm_store(J scope,J conn,J id,J kind,const char *secret){
    execute(sql,"INSERT INTO ixl_credentials(scope_id,connection_id,credential_id,kind,key_id,material) VALUES(?,?,?,?,?,?)",
        scope,conn,id,kind,txt(key_id()),txt(seal(secret)));
}

J adm_credential(J actor,J body){
    J conn=adm_resolve(actor,body),id=txt(token());
    const char *kind=adm_string(body,"kind"),*raw=adm_string(body,"material"),*secret=raw;
    if(eq(kind,"bearer"))secret=token();
    else if(eq(kind,"signature")){
        if(*raw){
            id=get(body,"credential_id");
            size_t size=0;
            require(adm_match(adm_string(body,"credential_id"),"[A-Za-z0-9_-]{1,96}")&&strlen(raw)==44&&!strpbrk(raw,"\r\n"),"invalid-key");
            unsigned char *key=unbase64(raw,&size);
            require(key&&size==32&&eq(base64(key,size,false),raw),"invalid-key");
        }else{
            unsigned char key[32];
            random_data(key,sizeof key);
            secret=base64(key,sizeof key,false);
        }
    }else if(eq(kind,"outbound")){
        require(strlen(raw)<=2048&&adm_match(raw,"[A-Za-z0-9._~+/=-]+"),"invalid-token");
    }else if(eq(kind,"woocommerce")){
        const char *consumer=adm_string(body,"consumer");
        require(adm_match(consumer,"ck_[a-zA-Z0-9]{40}")&&adm_match(raw,"cs_[a-zA-Z0-9]{40}"),"invalid-token");
        const char *joined=fmt("%s:%s",consumer,raw);
        secret=base64(joined,strlen(joined),false);
    }else{
        require(has(adm_connectors(),kind),"credential-kind");
        require(adm_secret(raw,8192),"invalid-token");
    }
    adm_store(get(actor,"scope"),conn,id,txt(kind),secret);
    if(*raw&&!eq(kind,"bearer"))return obj();
    if(eq(kind,"bearer"))secret=fmt("%s.%s",str(id),secret);
    return O("credential_id",id,"secret",txt(secret));
}

void adm_queue_secret(J route,J auth){
    J scope=get(route,"scope_id"),id=get(route,"connection_id"),channel=get(route,"channel");
    J prior=rows(sql,"SELECT kind,material,revoked_at IS NULL AND valid_from<=UTC_TIMESTAMP(6) "
        "AND (expires_at IS NULL OR expires_at>UTC_TIMESTAMP(6)) AS usable FROM ixl_credentials "
        "WHERE scope_id=? AND connection_id=? AND kind IN ('aws','cloudflare') AND status='active' FOR UPDATE",scope,id);
    J old=at(prior,0);
    if(auth&&len(prior)==1&&eq(val(old,"kind"),str(channel))&&yes(get(old,"usable"))&&
        json_object_equal(decode(unseal(val(old,"material"))),auth))return;
    if(len(prior))execute(sql,"UPDATE ixl_credentials SET revoked_at=UTC_TIMESTAMP(6),status='revoked' WHERE scope_id=? "
        "AND connection_id=? AND kind IN ('aws','cloudflare') AND status='active'",scope,id);
    if(auth)adm_store(scope,id,txt(token()),channel,json(auth));
}
