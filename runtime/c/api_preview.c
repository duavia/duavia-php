#include "api.h"

static J values(J state,const char *name){
    J body=get(state,"body"),raw=get(body,name);
    if(!raw)return obj();
    require(apiMap(raw),"invalid-fields");
    J columns=apiFields(get(state,"definition")),result=obj();
    apiEachObject(raw,k,v){
        J field=get(columns,k);
        require(field!=NULL,"invalid-fields");
        if(yes(get(body,"form"))&&apiIs(field,"type","integer")&&apiString(v)){
            const char *s=str(v);
            require(apiPattern("^-?(?:0|[1-9][0-9]{0,19})$",s)&&apiCompareNumber(s,"-9223372036854775808")>=0&&
                apiCompareNumber(s,"18446744073709551615")<=0,fmt("invalid-%s",k));
            v=decode(s);
        }
        apiValidate(field,v);
        put(result,k,apiNormalized(field,v));
    }
    return result;
}

static J resolve(J state,J data,J expected){
    J body=get(state,"body"),external=get(body,"external_id"),id=get(body,"connection_id"),scope=get(state,"scope"),key=get(body,"object_key");
    if(!*str(external)||get(body,"grants")){
        J current=values(state,"current");
        if(*str(external))put(current,"id",external);
        return current;
    }
    require(apiID(external,160)&&apiIs(body,"version","definition"),"identity");
    if(apiIs(body,"operation","create")&&apiIs(body,"direction","inbound")){
        if(one(sql,"SELECT status FROM ixl_identity_map WHERE scope_id=? AND connection_id=? AND object_key=? AND external_id=?",
            scope,id,key,external))fail(409,"identity-conflict");
        return obj();
    }
    const char *local=apiLocal(sql,str(scope),str(id),str(key),str(external),false);
    J current=apiRecord(sql,str(scope),str(key),local,false);
    put(current,"id",external);
    J columns=apiFields(get(state,"definition"));
    apiEachObject(columns,k,f){
        if(eq(k,"id")||!get(f,"mapping")||!get(current,k)||(!has(data,k)&&!has(expected,k)))continue;
        J r=one(sql,"SELECT external_id FROM ixl_identity_map WHERE scope_id=? AND connection_id=? AND object_key=? "
            "AND local_key=? AND status='active'",scope,id,get(f,"mapping"),get(current,k));
        if(!r)fail(409,"identity-unresolved");
        put(current,k,get(r,"external_id"));
    }
    return current;
}

static void filter(J rule,J current){
    if(len(rule)&&!apiEvaluate(rule,current))fail(403,"filter-denied");
}

static void checkWrite(J state,J current,J data,J expected){
    J body=get(state,"body"),def=get(state,"definition"),rule=get(state,"rule"),steps=get(state,"steps");
    const char *op=val(body,"operation");
    apiWriteCheck(def,op,data,expected,get(state,"allowed"),get(state,"read"));
    if(!eq(op,"create")){
        filter(rule,current);
        push(steps,txt("expected"));
        apiEachObject(expected,k,v){if(!has(current,k)||!json_object_equal(get(current,k),v))fail(409,"conflict");}
        J conditioned=get(apiOps(def,op),"expectedOnChange");
        each(conditioned,i){
            const char *name=str(at(conditioned,i));
            if(has(data,name)&&!json_object_equal(get(data,name),get(current,name))&&!has(expected,name))fail(409,"missing-expected");
        }
    }
    if(!eq(op,"delete")){
        push(steps,txt("after"));
        filter(rule,apiMerge(current,data));
    }
}

J apiScenarioPreview(J state){
    J body=get(state,"body"),steps=get(state,"steps"),def=get(state,"definition"),allowed=get(state,"allowed");
    const char *scope=val(state,"scope"),*conn=val(body,"connection_id"),*op=val(body,"operation"),*key=val(body,"object_key");
    push(steps,txt("identity"));
    J data=values(state,"data"),expected=values(state,"expected");
    J current=resolve(state,data,expected),mapping=NULL;
    push(steps,txt("fields"));push(steps,txt("record_filter"));
    bool target=apiIs(body,"direction","outbound");
    if(target||eq(op,"read")){
        require(!len(data)&&!len(expected),"invalid-document");
        J rule=get(body,"filters");
        if(rule){
            J readable=apiIntersection(get(state,"read"),get(apiOps(def,"read"),"filters")),usable=arr();
            each(readable,i)if(!has(get(state,"masks"),str(at(readable,i))))push(usable,at(readable,i));
            rule=apiFilter(sql,scope,conn,apiFields(def),usable,rule,0);
        }
        if(!yes(get(body,"list"))){
            filter(rule,current);
            filter(get(state,"rule"),current);
            filter(get(state,"readRule"),current);
        }
        if(target&&!get(body,"grants")){
            push(steps,txt("destination"));
            J r=one(sql,"SELECT destination,topic_arn,queue_url FROM ixl_connections WHERE scope_id=? AND connection_id=?",txt(scope),txt(conn));
            require(*val(r,"destination")||*val(r,"topic_arn")||*val(r,"queue_url"),"destination");
            mapping=apiMapping(sql,scope,conn,key,"outbound",op);
            if(mapping){
                J keys=apiKeys(get(mapping,"fields"));
                if(!apiSubset(keys,allowed))fail(403,"fields-denied");
                allowed=keys;
            }
        }
    }else{
        checkWrite(state,current,data,expected);
        current=data;allowed=apiKeys(data);
    }
    J visible=arr(),result=obj(),columns=get(def,"fields");
    each(columns,i){
        J f=at(columns,i);
        const char *name=val(f,"key");
        if(yes(get(f,"internal"))||!contains(allowed,name))continue;
        push(visible,txt(name));
        if(has(current,name)&&(!*val(body,"external_id")||get(body,"grants")))put(result,name,get(current,name));
    }
    if(target||eq(op,"read"))result=apiApplyMasks(get(state,"masks"),result);
    if(mapping&&len(result))result=apiTransform(mapping,result,def);
    return O("status",txt("allowed"),"fields",visible,"preview",result,"steps",steps);
}
