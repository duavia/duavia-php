#include "admin.h"
#include "api.h"

void adm_valid_rule(J rule,J table,int depth){
    require(depth<10&&apiMap(rule),"invalid-filter");
    if(has(rule,"and")||has(rule,"or")){
        J group=get(rule,has(rule,"and")?"and":"or");
        require(apiArray(group)&&len(group)>0&&len(group)<=100&&len(rule)==1,"invalid-filter");
        each(group,i)adm_valid_rule(at(group,i),table,depth+1);
        return;
    }
    J field=get(table,adm_string(rule,"field")),value=get(rule,"value");
    const char *op=adm_string(rule,"op");
    require(field&&!get(field,"mapping")&&adm_in(op,"eq in isNull gt lt gte lte"),"invalid-filter");
    if(eq(op,"isNull")){
        require(!has(rule,"value")||apiBool(value),"invalid-filter");
        return;
    }
    if(!adm_in(op,"eq in"))require(adm_in(val(field,"type"),"date datetime integer decimal"),"invalid-filter");
    J values=eq(op,"in")?value:A(value),normalized=arr();
    require(apiArray(values)&&len(values)>0&&len(values)<=200,"invalid-filter");
    each(values,i){
        J v=at(values,i);
        require(v!=NULL,"invalid-filter");
        apiValidate(field,v);
        push(normalized,apiNormalized(field,v));
    }
    put(rule,"value",eq(op,"in")?normalized:at(normalized,0));
}

void adm_valid_masks(J masks,const char *op,J granted){
    require(!masks||apiMap(masks),"invalid-mask");
    J names=adm_keys(masks);
    each(names,i){
        const char *name=str(at(names,i));
        J mask=get(masks,name);
        require(eq(op,"read")&&!eq(name,"id")&&contains(granted,name)&&
            ((len(mask)==1&&eq(val(mask,"op"),"redact"))||
             (len(mask)==2&&eq(val(mask,"op"),"mask")&&adm_num(get(mask,"keep"),1,16))),"invalid-mask");
    }
}

J adm_permission(J actor,J body){
    J scope=get(actor,"scope"),id=adm_resolve(actor,body),key=get(body,"object_key");
    const char *dir=adm_string(body,"direction"),*op=adm_string(body,"operation");
    if(yes(get(body,"remove"))){
        adm_affected(execute(sql,"DELETE FROM ixl_permissions WHERE scope_id=? AND connection_id=? AND object_key=? "
            "AND direction=? AND operation=?",scope,id,key,txt(dir),txt(op)));
        return obj();
    }
    J def=apiDefinition(sql,str(key));
    bool out=eq(dir,"outbound");
    require(out?adm_in(op,"create update delete export"):eq(dir,"inbound")&&apiOps(def,op),"operation");
    J granted=get(body,"fields"),allowed=get(apiOps(def,out?"read":op),"fields");
    require(apiArray(granted)&&apiSubset(granted,allowed),"fields");
    J rule=get(body,"record_filter"),masks=get(body,"masks");
    require(!rule||apiMap(rule),"invalid-filter");
    if(!out&&eq(op,"read"))require(apiOwner(def,rule),"partner-owner");
    if(len(rule))adm_valid_rule(rule,apiFields(def),0);
    adm_valid_masks(masks,op,granted);
    execute(sql,"INSERT INTO ixl_permissions(scope_id,connection_id,object_key,direction,operation,fields,record_filter,masks) "
        "VALUES(?,?,?,?,?,?,?,?) AS fresh ON DUPLICATE KEY UPDATE fields=fresh.fields,record_filter=fresh.record_filter,masks=fresh.masks",
        scope,id,key,txt(dir),txt(op),adm_serialized(granted),len(rule)?adm_serialized(rule):NULL,len(masks)?adm_serialized(masks):NULL);
    return obj();
}

J adm_identity(J actor,J body){
    const char *conn=str(adm_resolve(actor,body)),*scope=val(actor,"scope"),*key=adm_string(body,"object_key");
    J def=apiDefinition(sql,key),identity=get(def,"identity"),parts=get(body,"identity_key");
    size_t count=len(get(identity,"localKey"));
    if(count&&get(get(identity,"tenant"),"column"))count--;
    require(count>0&&apiArray(parts)&&len(parts)==count&&adm_id(get(body,"external_id"),160),"identity");
    const char *local="[";
    each(parts,i){
        require(apiString(at(parts,i)),"identity");
        local=fmt("%s%s%s",local,i?", ":"",json(at(parts,i)));
    }
    local=fmt("%s]",local);
    apiRecord(sql,scope,key,local,false);
    return O("external_id",txt(apiExternal(sql,scope,conn,key,local,val(body,"external_id"),false)));
}
