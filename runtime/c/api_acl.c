#include "api.h"

J fields(J def);
J apiFields(J def){return fields(def);}
J apiOps(J def,const char *op){return get(get(def,"operations"),op);}

J apiDefinition(DB *db,const char *key){
    if(!valid_key(key))fail(404,"not-found");
    J row=one(db,"SELECT definition FROM ixl_objects WHERE object_key=? AND status='active'",txt(key));
    J def=apiDecoded(get(row,"definition"));
    if(!apiMap(def)||!apiIs(def,"key",key))fail(404,"not-found");
    return def;
}

J apiGrantRule(DB *db,const char *scope,const char *conn,const char *key,const char *direction,const char *op){
    J row=one(db,"SELECT p.fields,p.record_filter,p.masks FROM ixl_permissions p "
        "JOIN ixl_connections c USING(scope_id,connection_id) JOIN ixl_scopes s ON s.scope_id=p.scope_id "
        "WHERE p.scope_id=? AND p.connection_id=? AND p.object_key=? AND p.direction=? AND p.operation=? "
        "AND c.status='active' AND s.status='active'",txt(scope),txt(conn),txt(key),txt(direction),txt(op));
    if(!row)return NULL;
    return O("fields",apiDecoded(get(row,"fields")),"record_filter",apiDecoded(get(row,"record_filter")),"masks",apiDecoded(get(row,"masks")));
}

static bool evaluate(J rule,J data,int depth){
    if(!apiMap(rule)||!len(rule)||depth>12)return false;
    bool any=has(rule,"or");
    if(any||has(rule,"and")){
        J list=get(rule,any?"or":"and");
        if(!apiArray(list)||!len(list))return false;
        each(list,i){if(evaluate(at(list,i),data,depth+1)==any)return any;}
        return !any;
    }
    const char *name=val(rule,"field"),*op=val(rule,"op");
    if(!has(data,name))return false;
    J value=get(data,name),arg=get(rule,"value");
    if(eq(op,"isNull"))return (!value)==(!arg||yes(arg));
    if(eq(op,"eq"))return json_object_equal(value,arg);
    if(eq(op,"in")){
        if(apiArray(arg))each(arg,i){if(json_object_equal(value,at(arg,i)))return true;}
        return false;
    }
    if(!value||!arg)return false;
    const char *a=str(value),*b=str(arg),*decimal="^-?[0-9]+(?:\\.[0-9]+)?$";
    int cmp=apiPattern(decimal,a)&&apiPattern(decimal,b)?apiCompareNumber(a,b):strcmp(a,b);
    return (eq(op,"gt")&&cmp>0)||(eq(op,"lt")&&cmp<0)||(eq(op,"gte")&&cmp>=0)||(eq(op,"lte")&&cmp<=0);
}

bool apiEvaluate(J rule,J data){return evaluate(rule,data,0);}

bool apiMatches(DB *db,const char *scope,const char *conn,const char *key,const char *direction,const char *op,J data){
    J grant=apiGrantRule(db,scope,conn,key,direction,op),rule=get(grant,"record_filter");
    return grant&&(!rule||apiEvaluate(rule,data));
}

bool apiOwner(J def,J rule){
    J all=get(def,"fields");
    each(all,i){
        J f=at(all,i);
        if(!yes(get(f,"internal")))continue;
        while(len(rule)==1&&len(get(rule,"and"))==1)rule=at(get(rule,"and"),0);
        J value=get(rule,"value");
        if(len(rule)!=3||!apiIs(rule,"field","duaviaOwner")||!apiIs(rule,"op","eq")||!*str(value))return false;
        if(apiIs(f,"type","integer"))return apiInt(value);
        return apiString(value);
    }
    return true;
}

J apiGrant(DB *db,const char *scope,const char *conn,const char *key,const char *op){
    J def=apiDefinition(db,key),grant=apiGrantRule(db,scope,conn,key,"inbound",op);
    J model=apiOps(def,op);
    if(!model||!grant||(eq(op,"read")&&!apiOwner(def,get(grant,"record_filter"))))fail(403,"denied");
    J allowed=apiIntersection(get(model,"fields"),get(grant,"fields"));
    if(eq(op,"export")){
        J read=apiGrant(db,scope,conn,key,"read"),out=apiGrantRule(db,scope,conn,key,"outbound",op);
        allowed=apiIntersection(apiIntersection(allowed,get(read,"fields")),get(out,"fields"));
        if(!contains(allowed,"id"))fail(403,"fields-denied");
    }
    if(eq(op,"read")&&!len(allowed))fail(403,"fields-denied");
    return O("definition",def,"fields",allowed);
}

J apiMasks(DB *db,const char *scope,const char *conn,const char *key){
    J row=apiGrantRule(db,scope,conn,key,"inbound","read");
    if(!row)fail(403,"denied");
    return get(row,"masks");
}

J apiApplyMasks(J masks,J data){
    J result=apiMerge(data,NULL);
    apiEachObject(masks,k,item){
        if(!get(data,k))continue;
        const char *s=val(data,k);
        int n=(int)num(get(item,"keep")),length=(int)apiChars(s);
        if(n>0&&length>n){
            while(length-->n){s++;while(((unsigned char)*s&192)==128)s++;}
            put(result,k,txt(fmt("***%s",s)));
        }else put(result,k,txt("***"));
    }
    return result;
}

J apiMask(DB *db,const char *scope,const char *conn,const char *key,J data){
    return apiApplyMasks(apiMasks(db,scope,conn,key),data);
}
