#include "partner.h"

static J outbound_grant(J route,J keys,J read,const char *destination){
    const char *method=val(route,"method"),*path=adm_string(route,"path");
    const char *base=partner_base(destination);
    require(strlen(path)<=1024&&strlen(base)+strlen(path)<=2048,"invalid-path");
    partner_path(path,true);
    bool deleting=apiIs(route,"operation","delete");
    require(eq(method,"POST")||(!deleting&&apiIn(method,"PUT PATCH"))||
        (deleting&&eq(method,"DELETE")&&strstr(path,"{id}")&&!len(keys)),"invalid-method");
    require(apiSubset(keys,read)&&contains(read,"id"),"fields-denied");
    return apiUnion(A(txt("id")),keys);
}

static J inbound_grant(J def,J route,J keys,J rule){
    const char *op=val(route,"operation");
    J options=apiOps(def,op),allowed=get(options,"fields");
    require(options&&apiIs(route,"method","POST")&&apiIs(route,"path",""),"invalid-method");
    require(eq(op,"create")?!rule:contains(keys,"id"),"partner-owner");
    J selected=arr();
    each(keys,i)if(!eq(str(at(keys,i)),"id"))push(selected,at(keys,i));
    require(apiSubset(selected,allowed)&&apiSubset(allowed,selected),"fields-denied");
    require(!eq(op,"update")||len(selected)>0,"empty-update");
    return selected;
}

static J compile_link(J def,J route,J masks){
    J paths=get(route,"fields"),tree=apiTree(paths),segments=obj();
    apiEachObject(paths,k,path){put(segments,k,adm_split(str(path),"."));}
    const char *pathText=val(route,"path"),*slot=strstr(pathText,"{id}");
    J parts=slot?A(txt(fmt("%.*s",(int)(slot-pathText),pathText)),txt(slot+4)):A(txt(pathText));
    J compiled=O("tree",tree,"segments",segments,"route",parts);
    J mapping=adm_clean(route,"direction operation method path fields");
    put(mapping,"format",txt("json"));
    put(mapping,"root",txt(""));
    put(mapping,"object_key",get(def,"key"));
    put(mapping,"compiled",compiled);
    J transforms=get(route,"transforms");
    put(mapping,"transforms",transforms?transforms:obj());
    apiTransformCheck(mapping);
    apiEachObject(transforms,key,spec){
        if(apiIn(val(spec,"op"),"mask redact"))
            require(apiIs(route,"direction","outbound")&&json_object_equal(spec,get(masks,key)),"invalid-mask");
    }
    return mapping;
}

void partner_grants(J def,J item,J rule,const char *destination,J grants,J links){
    J read=get(apiOps(def,"read"),"fields"),masks=get(item,"masks"),seen=obj(),routes=get(item,"routes");
    if(apiOps(def,"read")){
        require(apiArray(read)&&contains(read,"id"),"fields-denied");
        adm_valid_masks(masks,"read",read);
        require(apiOwner(def,rule),"partner-owner");
        push(grants,O("direction",txt("inbound"),"operation",txt("read"),"fields",read,"record_filter",rule,"masks",masks));
    }else require(!len(masks),"invalid-mask");
    require(!routes||(apiArray(routes)&&len(routes)<=6),"invalid-mapping");
    each(routes,i){
        J route=at(routes,i),paths=get(route,"fields");
        const char *dir=adm_string(route,"direction"),*op=adm_string(route,"operation");
        const char *pair=fmt("%s:%s",dir,op);
        require(apiIn(dir,"inbound outbound")&&apiIn(op,"create update delete")&&!has(seen,pair),"invalid-operation");
        put(seen,pair,boolean(true));
        require(apiMap(paths)&&(len(paths)||apiIs(route,"method","DELETE")),"invalid-fields");
        J keys=apiKeys(paths);
        J granted=eq(dir,"outbound")?outbound_grant(route,keys,read,destination):inbound_grant(def,route,keys,rule);
        push(links,compile_link(def,route,masks));
        J grant=O("direction",txt(dir),"operation",txt(op),"fields",granted);
        if(rule)put(grant,"record_filter",rule);
        push(grants,grant);
    }
    J names=apiKeys(get(def,"operations"));
    each(names,i){
        const char *op=str(at(names,i));
        require(eq(op,"read")||has(seen,fmt("inbound:%s",op)),"permission");
    }
    require(len(grants)>0,"permission");
}
