#include "api.h"

J apiUnpack(J row){
    J stored=apiDecoded(get(row,"fields"));
    if(get(stored,"compiled")||apiIs(row,"format","ngds")){
        put(row,"fields",get(stored,"paths"));
        J extras=apiSelect(stored,"connector schema compiled transforms");
        apiEachObject(extras,name,v){put(row,name,v);}
    }else put(row,"fields",stored);
    return row;
}

J apiMapping(DB *db,const char *scope,const char *conn,const char *key,const char *direction,const char *op){
    J row=one(db,"SELECT object_key,direction,operation,method,path,fields,format,root FROM ixl_rest_mappings "
        "WHERE scope_id=? AND connection_id=? AND object_key=? AND direction=? AND operation=?",
        txt(scope),txt(conn),txt(key),txt(direction),txt(op));
    return row?apiUnpack(row):NULL;
}

void apiPutPath(J data,const char *path,J value){
    require(apiMap(data)&&path&&strlen(path)<=512,"invalid-fields");
    char *start=copy(path);
    for(int depth=0;depth<16;depth++){
        char *dot=strchr(start,'.');
        if(dot)*dot=0;
        require(apiPattern("^[A-Za-z_][A-Za-z0-9_-]*$",start),"invalid-fields");
        if(!dot){
            require(!has(data,start),"invalid-fields");
            put(data,start,value);
            return;
        }
        if(!has(data,start))put(data,start,obj());
        data=get(data,start);
        require(apiMap(data),"invalid-fields");
        start=dot+1;
    }
    fail(422,"invalid-fields");
}

J apiGetPath(J data,const char *path){
    char *state=NULL;
    for(char *part=strtok_r(copy(path),".",&state);part;part=strtok_r(NULL,".",&state))data=get(data,part);
    return data;
}

J apiTree(J columns){
    require(apiMap(columns),"invalid-fields");
    J tree=obj();
    apiEachObject(columns,key,path){
        require(apiString(path),"invalid-fields");
        apiPutPath(tree,str(path),txt(key));
    }
    return tree;
}

static void extract(J result,J tree,J payload){
    require(apiMap(payload),"invalid-fields");
    apiEachObject(payload,k,v){
        J branch=get(tree,k);
        require(branch!=NULL,"invalid-fields");
        if(apiMap(branch))extract(result,branch,v);
        else put(result,str(branch),v);
    }
}

J apiExtract(J tree,J payload){
    J result=obj();
    extract(result,tree,payload);
    return result;
}

static J envelope(J mapping,J payload){
    J event=get(mapping,"event"),paths=get(mapping,"fields"),expected=obj();
    J body=apiSelect(event,"event_id root_event_id delivery_id correlation_id operation object_key batch_id");
    J names=apiWords("event_id root_event_id delivery_id correlation_id");
    each(names,i)require(apiID(get(body,str(at(names,i))),96),"invalid-id");
    require(apiID(get(payload,"id"),160)&&apiIs(body,"object_key",val(mapping,"object_key"))&&
        apiIs(body,"operation",val(mapping,"operation")),"event-operation");
    if(apiIs(body,"operation","export"))require(apiID(get(body,"batch_id"),96),"invalid-id");
    put(body,"data",payload);
    apiEachObject(get(event,"expected"),k,value){if(get(paths,k))put(expected,val(paths,k),value);}
    if(len(expected))put(body,"expected",expected);
    return body;
}

J apiEncode(J mapping,J data){
    J values=apiTransform(mapping,data,NULL),body=obj(),columns=get(mapping,"fields");
    apiEachObject(columns,key,path){
        require(has(values,key),"invalid-fields");
        apiPutPath(body,str(path),get(values,key));
    }
    if(apiIs(mapping,"connector","shopify")){
        bool updateOp=apiIs(mapping,"operation","update");
        if(updateOp){
            const char *remote=val(mapping,"remote"),*prefix="gid://shopify/Customer/";
            if(!strncmp(remote,prefix,strlen(prefix)))remote+=strlen(prefix);
            require(apiPattern("^[0-9]{1,32}$",remote),"connector-id");
            put(body,"id",txt(fmt("%s%s",prefix,remote)));
        }
        const char *method=updateOp?"customerUpdate":"customerCreate";
        body=O("query",txt(fmt("mutation($input:CustomerInput!){%s(input:$input){customer{id} userErrors{field message}}}",method)),
            "variables",O("input",body));
    }
    if(apiIs(mapping,"connector","sap")&&apiIs(mapping,"operation","create"))put(body,"BusinessPartnerCategory",txt("2"));
    if(apiIs(mapping,"format","ixl"))body=envelope(mapping,body);
    J raw=apiWriteBody(mapping,body);
    if(len(raw)>1048576)fail(413,"mapped-size");
    return O("body",txt(base64(str(raw),len(raw),false)),"media",txt(apiMedia(val(mapping,"format"))));
}

J apiMapped(const char *scope,const char *conn,J args){
    const char *key=str(at(args,1)),*op=str(at(args,2)),*idem=str(at(args,3));
    J grant=apiGrant(sql,scope,conn,key,op),def=get(grant,"definition"),expected=at(args,4);
    J mapping=apiMapping(sql,scope,conn,key,"inbound",op);
    if(!mapping)fail(404,"not-found");
    size_t size=0;
    unsigned char *raw=unbase64(str(at(args,5)),&size);
    if(!raw||size>1048576)fail(400,"invalid-document");
    J payload=apiDecodeBody(mapping,def,raw,size,str(at(args,6)));
    if(apiIs(mapping,"format","ixl")){
        require(!expected,"unexpected-header");
        require(apiIs(payload,"object_key",key)&&apiIs(payload,"operation",op),"event-operation");
        J tree=apiTree(get(mapping,"fields"));
        if(has(payload,"data"))put(payload,"data",apiExtract(tree,get(payload,"data")));
        if(has(payload,"expected"))put(payload,"expected",apiExtract(tree,get(payload,"expected")));
        return apiEvent(scope,conn,idem,payload);
    }
    if(apiIn(val(mapping,"format"),"xml msgpack json"))payload=apiExtract(apiTree(get(mapping,"fields")),payload);
    J changes=apiTransform(mapping,payload,def),remote=get(changes,"id");
    if(!eq(op,"create")||has(changes,"id"))require(apiID(remote,160),"invalid-id");
    if(remote)own(json_object_get(remote));
    json_object_object_del(changes,"id");
    return apiReceive(scope,conn,idem,key,op,remote,changes,expected?expected:obj(),NULL);
}
