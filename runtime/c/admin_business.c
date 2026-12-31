#include "admin.h"
#include "api.h"
#include "worker.h"
#include <dirent.h>
#include <sys/stat.h>
#include <errno.h>

#define REVIEWS " FROM ixl_business_reviews r JOIN ixl_inbox i USING(request_id,scope_id) " \
    "JOIN ixl_connections c USING(scope_id,connection_id) WHERE r.scope_id=? AND r.status='pending' AND i.status='pending'"
#define ROUTE " WHERE scope_id=? AND object_key=? AND operation=?"

static J plugins(void){
    J result=arr();
    const char *path=fmt("%s/plugins",home);
    DIR *dir=opendir(path);
    if(!dir){
        if(errno!=ENOENT)fail(503,"business-plugin");
        return result;
    }
    struct dirent *entry;
    while((entry=readdir(dir))){
        if(!valid_name(entry->d_name))continue;
        struct stat sb;
        if(!lstat(fmt("%s/%s",path,entry->d_name),&sb)&&S_ISREG(sb.st_mode)&&!(sb.st_mode&0022)&&(sb.st_mode&0111))
            push(result,txt(entry->d_name));
    }
    closedir(dir);
    return adm_sorted(result);
}

static J review_detail(J scope,J id){
    J row=one(sql,"SELECT i.object_key,i.operation,i.data,i.expected,r.before_data" REVIEWS " AND r.request_id=?",scope,id);
    if(!row)fail(409,"conflict");
    J data=adm_decoded(row,"data"),before=adm_decoded(row,"before_data"),current=obj();
    if(len(before)){
        J model=one(sql,"SELECT definition FROM ixl_objects WHERE object_key=? AND definition IS NOT NULL",get(row,"object_key"));
        J properties=get(adm_decoded(model,"definition"),"fields");
        each(properties,i){
            J f=at(properties,i);
            const char *key=val(f,"key");
            if(has(before,key)&&!get(f,"mapping")&&!yes(get(f,"internal"))&&(has(data,key)||eq(val(row,"operation"),"delete")))
                put(current,key,get(before,key));
        }
    }
    return O("data",data,"current",current,"expected",adm_decoded(row,"expected"));
}

static J business_options(J scope,J body){
    if(*adm_string(body,"request_id"))return review_detail(scope,get(body,"request_id"));
    J count=get(one(sql,"SELECT COUNT(*) AS n" REVIEWS,scope),"n");
    if(yes(get(body,"reviews"))){
        J page=get(body,"page");
        require(!page||adm_num(page,0,1000000),"page");
        J items=rows(sql,"SELECT r.request_id,i.object_key,i.operation,c.connection_key,i.external_id,r.created_at"
            REVIEWS " ORDER BY r.created_at,r.request_id LIMIT 25 OFFSET ?",scope,integer(num(page)*25));
        return O("count",count,"reviews",items);
    }
    J routes=rows(sql,"SELECT object_key,operation,mode,target,route_id FROM ixl_business_routes WHERE scope_id=?",scope),lookup=obj();
    each(routes,i){
        J row=at(routes,i);
        put(lookup,fmt("%s:%s",val(row,"object_key"),val(row,"operation")),row);
    }
    J models=rows(sql,"SELECT object_key,definition FROM ixl_objects WHERE definition IS NOT NULL "
        "AND status IN ('active','paused') ORDER BY object_key");
    J items=arr(),ops=apiWords("create update delete");
    each(models,i){
        J row=at(models,i),model=adm_decoded(row,"definition");
        if(!yes(get(model,"writesConfirmed")))continue;
        each(ops,j){
            const char *op=str(at(ops,j));
            if(!apiOps(model,op))continue;
            J route=get(lookup,fmt("%s:%s",val(row,"object_key"),op));
            if(!route)route=O("object_key",get(row,"object_key"),"operation",txt(op),"mode",txt("sql"));
            push(items,route);
        }
    }
    return O("count",count,"routes",items,"plugins",plugins(),"procedures",boolean(!eq(val(get(config,"source"),"driver"),"sqlite")));
}

static void save_route(J scope,J body){
    const char *key=adm_string(body,"object_key"),*op=adm_string(body,"operation"),*mode=adm_string(body,"mode");
    require(valid_key(key)&&adm_in(op,"create update delete")&&adm_in(mode,"sql procedure rest plugin manual"),"business-route");
    J row=one(sql,"SELECT definition FROM ixl_objects WHERE object_key=? AND definition IS NOT NULL FOR SHARE",txt(key));
    J model=adm_decoded(row,"definition");
    require(yes(get(model,"writesConfirmed"))&&apiOps(model,op),"operation-denied");
    J old=one(sql,"SELECT route_id,mode,target,token FROM ixl_business_routes" ROUTE " FOR UPDATE",scope,txt(key),txt(op));
    if(!json_object_equal(get(old,"route_id"),get(body,"route_id")))fail(409,"conflict");
    J target=NULL,secret=NULL;
    const char *address=adm_string(body,"target");
    if(eq(mode,"procedure")){
        require(!eq(val(get(config,"source"),"driver"),"sqlite")&&
            adm_match(address,"[a-zA-Z][a-zA-Z0-9_]{0,63}([.][a-zA-Z][a-zA-Z0-9_]{0,63})?"),"business-procedure");
        target=txt(address);
    }else if(eq(mode,"plugin")){
        require(worker_plugin(address)!=NULL,"business-plugin");
        target=txt(address);
    }else if(eq(mode,"rest")){
        require(adm_secret(address,2048)&&!strchr(address,'?')&&strlen(address)>8,"invalid-endpoint");
        const char *path=strchr(address+8,'/');
        require(!path||path[1]!='/',"invalid-endpoint");
        worker_ip(address,1);
        target=txt(address);
        const char *raw=adm_string(body,"token");
        if(*raw){
            require(strlen(raw)<=2048&&adm_match(raw,"[A-Za-z0-9._~+/=-]+"),"invalid-token");
            secret=txt(seal(raw));
        }else{
            require(eq(val(old,"mode"),mode)&&eq(val(old,"target"),address)&&get(old,"token"),"invalid-token");
            secret=get(old,"token");
        }
    }
    if(!old){
        adm_affected(execute(sql,"INSERT INTO ixl_business_routes(scope_id,object_key,operation,mode,target,token,route_id) VALUES(?,?,?,?,?,?,?)",
            scope,txt(key),txt(op),txt(mode),target,secret,txt(token())));
        return;
    }
    if(eq(val(old,"mode"),mode)&&json_object_equal(get(old,"target"),target)&&json_object_equal(get(old,"token"),secret))return;
    if(one(sql,"SELECT 1 FROM ixl_business_reviews r JOIN ixl_inbox i USING(request_id,scope_id) WHERE r.route_id=? "
        "AND i.status IN ('pending','processing') LIMIT 1",get(old,"route_id")))fail(409,"business-in-progress");
    adm_affected(execute(sql,"UPDATE ixl_business_routes SET mode=?,target=?,token=?,route_id=?" ROUTE,
        txt(mode),target,secret,txt(token()),scope,txt(key),txt(op)));
}

J adm_business(J actor,const char *action,J body){
    J scope=get(actor,"scope");
    if(eq(action,"businessList"))return business_options(scope,body);
    if(eq(action,"businessSave"))save_route(scope,body);
    else{
        J decision=txt(eq(action,"businessApprove")?"approved":"rejected"),id=get(body,"request_id");
        adm_affected(execute(sql,"UPDATE ixl_business_reviews SET status=?,decided_by=?,decided_at=UTC_TIMESTAMP(6) "
            "WHERE scope_id=? AND request_id=? AND status='pending'",decision,get(actor,"admin"),scope,id));
        adm_affected(execute(sql,"UPDATE ixl_inbox SET next_attempt_at=UTC_TIMESTAMP(6) WHERE scope_id=? AND request_id=? "
            "AND status='pending' AND next_attempt_at IS NULL",scope,id));
    }
    return obj();
}
