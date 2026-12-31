#include "api.h"

J apiRecord(DB *db,const char *scope,const char *key,const char *local,bool lock){
    if(!valid_key(key))fail(404,"not-found");
    const char *suffix=lock?" FOR UPDATE":"";
    J row;
    if(get(config,"source")){
        row=one(db,fmt("SELECT data AS _data FROM ixl_source_rows WHERE scope_id=? AND object_key=? AND local_key=?%s",suffix),txt(scope),txt(key),txt(local));
    }else{
        const char *view=quote(db,fmt("ixl_src_%s",key));
        row=one(db,fmt("SELECT _data FROM %s WHERE _scope=? AND _key=?%s",view,suffix),txt(scope),txt(local));
    }
    J data=apiDecoded(get(row,"_data"));
    if(!apiIs(data,"id",local))fail(404,"not-found");
    return data;
}

const char *apiLocal(DB *db,const char *scope,const char *conn,const char *key,const char *id,bool lock){
    J row=one(db,fmt("SELECT local_key,status FROM ixl_identity_map WHERE scope_id=? AND connection_id=? "
        "AND object_key=? AND external_id=?%s",lock?" FOR UPDATE":""),txt(scope),txt(conn),txt(key),txt(id));
    if(!apiIs(row,"status","active"))fail(404,"not-found");
    return val(row,"local_key");
}

const char *apiExternal(DB *db,const char *scope,const char *conn,const char *key,const char *local,const char *proposed,bool history){
    const char *query="SELECT external_id,status FROM ixl_identity_map WHERE scope_id=? AND connection_id=? AND object_key=? AND local_key=?";
    J s=txt(scope),c=txt(conn),k=txt(key),l=txt(local);
    J row=one(db,query,s,c,k,l);
    if(!row){
        J remote=txt(proposed&&*proposed?proposed:uuid());
        require(apiID(remote,160),"invalid-external-id");
        execute(db,"INSERT INTO ixl_identity_map(scope_id,connection_id,object_key,external_id,local_key,logical_identity) "
            "VALUES(?,?,?,?,?,MD5(?)) ON DUPLICATE KEY UPDATE external_id=external_id",s,c,k,remote,l,l);
        row=one(db,fmt("%s FOR UPDATE",query),s,c,k,l);
    }
    if(!row||(!history&&!apiIs(row,"status","active"))||(proposed&&*proposed&&!apiIs(row,"external_id",proposed)))fail(409,"identity-conflict");
    return val(row,"external_id");
}

J apiProject(DB *db,const char *scope,const char *conn,J def,const char *local,J data,J allowed,bool history){
    J out=obj(),columns=get(def,"fields");
    each(columns,i){
        J f=at(columns,i);
        const char *key=val(f,"key");
        if(!has(data,key)||yes(get(f,"internal"))||!contains(allowed,key))continue;
        J value=get(data,key);
        if(value&&get(f,"mapping")){
            const char *identity=eq(key,"id")?local:str(value);
            value=txt(apiExternal(db,scope,conn,val(f,"mapping"),identity,NULL,history));
        }
        put(out,key,value);
    }
    return apiMask(db,scope,conn,val(def,"key"),out);
}

J apiRead(DB *db,const char *scope,const char *conn,const char *key,J def,J allowed,const char *id){
    const char *local=apiLocal(db,scope,conn,key,id,false);
    J data=apiRecord(db,scope,key,local,false);
    if(!apiMatches(db,scope,conn,key,"inbound","read",data))fail(404,"not-found");
    return apiProject(db,scope,conn,def,local,data,allowed,false);
}
