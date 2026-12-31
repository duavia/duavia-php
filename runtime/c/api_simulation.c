#include "api.h"

J apiScenarioPreview(J state);

static J readGrant(J state,const char *dir,const char *op){
    J body=get(state,"body"),grants=get(body,"grants");
    if(grants){
        require(apiArray(grants),"permission");
        each(grants,i){
            J g=at(grants,i);
            if(!apiIs(g,"direction",dir)||!apiIs(g,"operation",op))continue;
            if(get(g,"record_filter"))adm_valid_rule(get(g,"record_filter"),apiFields(get(state,"definition")),0);
            return g;
        }
        return NULL;
    }
    return apiGrantRule(sql,val(state,"scope"),val(body,"connection_id"),val(body,"object_key"),dir,op);
}

static void selectGrants(J state){
    J body=get(state,"body"),def=get(body,"definition");
    const char *op=val(body,"operation"),*dir=val(body,"direction");
    if(!def){
        const char *version=val(body,"version");
        require(eq(version,"definition")||(eq(version,"draft")&&apiIs(state,"scope","default")),"permission");
        J row=one(sql,"SELECT definition,draft,status FROM ixl_objects WHERE object_key=?",get(body,"object_key"));
        def=apiDecoded(get(row,version));
        if(!apiMap(def))fail(404,"not-found");
        if(eq(version,"definition")&&!apiIs(row,"status","active")&&!get(body,"grants"))fail(403,"operation-denied");
    }
    put(state,"definition",def);
    push(get(state,"steps"),txt("permissions"));
    require(apiIn(dir,"inbound outbound")&&(apiIn(op,"create update delete")||(eq(op,"read")&&eq(dir,"inbound"))),"operation");
    J readGrantValue=readGrant(state,"inbound","read");
    J read=apiIntersection(get(apiOps(def,"read"),"fields"),get(readGrantValue,"fields"));
    J rule=get(readGrantValue,"record_filter");
    put(state,"readRule",rule);
    put(state,"read",read);
    put(state,"masks",get(readGrantValue,"masks"));
    J grant=readGrant(state,dir,op);
    if(!grant)fail(403,"denied");
    put(state,"rule",get(grant,"record_filter"));
    J allowed=get(grant,"fields");
    if(eq(dir,"outbound")||eq(op,"read")){
        if(!apiOwner(def,rule))fail(403,"partner-owner");
        allowed=apiIntersection(read,allowed);
        if(!len(allowed)||(eq(dir,"outbound")&&!contains(allowed,"id")))fail(403,"fields-denied");
        if(get(body,"fields")){
            J requested=get(body,"fields");
            if(!len(requested)||!apiSubset(requested,allowed))fail(403,"fields-denied");
            allowed=requested;
        }
    }else allowed=apiIntersection(allowed,get(apiOps(def,op),"fields"));
    put(state,"allowed",allowed);
}

J apiSimulate(const char *scope,J body){
    J steps=A(txt("object")),state=O("scope",txt(scope),"body",body,"steps",steps);
    jmp_buf h,*old=handler;
    handler=&h;
    if(setjmp(h)){
        handler=old;
        if(error_status>=500)fail(error_status,error_code);
        const char *status=error_status==409?"conflict":error_status==403||error_status==404?"denied":"invalid";
        return O("status",txt(status),"code",txt(error_code),"steps",steps);
    }
    selectGrants(state);
    J result=apiScenarioPreview(state);
    handler=old;
    return result;
}

J preview(const char *scope,const char *conn,J body){
    J request=apiSelect(body,"object_key operation external_id data expected filters fields");
    put(request,"connection_id",txt(conn));
    put(request,"version",txt("definition"));
    put(request,"direction",txt("inbound"));
    bool empty=!*val(request,"external_id");
    put(request,"list",boolean(apiIs(request,"operation","read")&&empty));
    if(empty&&apiIn(val(request,"operation"),"update delete"))
        return O("allowed",boolean(false),"conflict",boolean(false),"code",txt("invalid-id"),"fields",arr());
    J result=apiSimulate(scope,request);
    const char *code=val(result,"code");
    if(!*code)code="ok";
    if(apiIn(code,"not-found partner-owner filter-denied"))code="denied";
    return O("allowed",boolean(apiIs(result,"status","allowed")),"conflict",boolean(apiIs(result,"status","conflict")),
        "code",txt(code),"fields",apiUnion(NULL,get(result,"fields")));
}

J simulate(J actor,const char *action,J body){
    const char *scope=val(actor,"scope");
    if(eq(action,"simulationRun")){
        require(!get(body,"definition")&&!get(body,"list"),"action");
        put(body,"form",boolean(true));
        return apiSimulate(scope,body);
    }
    require(eq(action,"simulationOptions"),"action");
    J entries=rows(sql,"SELECT object_key,label,definition,draft,status FROM ixl_objects ORDER BY object_key"),objects=arr();
    each(entries,i){
        J row=at(entries,i);
        for(int n=0;n<2;n++){
            const char *version=n?"draft":"definition";
            J def=apiDecoded(get(row,version));
            if(!def||(n&&!eq(scope,"default")))continue;
            J columns=get(def,"fields"),visible=arr();
            each(columns,j)push(visible,apiSelect(at(columns,j),"key type mapping internal nullable"));
            push(objects,O("object_key",get(row,"object_key"),"label",get(def,"label"),"status",get(row,"status"),
                "version",txt(version),"operations",get(def,"operations"),"fields",visible));
        }
    }
    return O("objects",objects,"connections",rows(sql,"SELECT connection_id,connection_key FROM ixl_connections WHERE scope_id=? ORDER BY connection_key",txt(scope)));
}
