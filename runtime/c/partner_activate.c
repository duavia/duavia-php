#include "partner.h"
#include "worker.h"

static void configure_grants(DB *db,J actor,J id,J object){
    J key=get(object,"key"),grants=get(object,"grants"),links=get(object,"links");
    each(grants,i){
        J grant=clone(at(grants,i));
        put(grant,"connection_id",id);
        put(grant,"object_key",key);
        adm_permission(actor,grant);
    }
    each(links,i){
        J route=at(links,i);
        J stored=O("paths",get(route,"fields"),"compiled",get(route,"compiled"),"transforms",get(route,"transforms"));
        execute(db,"INSERT INTO ixl_rest_mappings(scope_id,connection_id,object_key,direction,operation,method,path,fields,format,root) "
            "VALUES(?,?,?,?,?,?,?,?,'json','')",get(actor,"scope"),id,key,get(route,"direction"),get(route,"operation"),
            get(route,"method"),get(route,"path"),adm_serialized(stored));
    }
}

J partner_activate(DB *db,J actor,J body,J request,J plans,J objects,const char *endpoint,bool single){
    const char *destination=adm_string(request,"destination");
    if(*destination){
        worker_ip(destination,0);
        const char *raw=adm_string(body,"token");
        require(strlen(raw)<=2048&&adm_match(raw,"[A-Za-z0-9._~+/=-]+"),"invalid-token");
    }
    each(plans,i)prepare_object(db,at(plans,i),true);
    J partnerName=get(request,"partner"),result=O("endpoint",txt(endpoint),"partner",partnerName);
    DB *original=sql;
    jmp_buf h,*old=handler;
    handler=&h;
    if(setjmp(h)){
        handler=old;
        sql=original;
        rollback(db);
        fail(error_status,error_code);
    }
    sql=db;
    begin(db);
    each(plans,i)activate_object(db,at(plans,i),true);
    J created=adm_connection(actor,O("channel",txt("https"),"connection_key",partnerName,"destination",txt(destination)));
    J id=get(created,"connection_id");
    if(*destination)adm_credential(actor,O("connection_id",id,"kind",txt("outbound"),"material",get(body,"token")));
    J credential=adm_credential(actor,O("connection_id",id,"kind",txt("bearer")));
    J keys=arr();
    each(objects,i){
        J item=at(objects,i);
        configure_grants(db,actor,id,item);
        push(keys,get(item,"key"));
    }
    put(result,single?"object_key":"objects",single?at(keys,0):keys);
    result=apiMerge(apiMerge(result,created),credential);
    commit(db);
    sql=original;
    handler=old;
    return result;
}
