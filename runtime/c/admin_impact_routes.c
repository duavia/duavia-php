#include "admin.h"
#include "api.h"

static J predicate(J rule){
    if(get(rule,"field"))return A(get(rule,"field"));
    J result=arr(),list=get(rule,has(rule,"or")?"or":"and");
    each(list,i)result=apiUnion(result,predicate(at(list,i)));
    return result;
}

static const char *route_key(J row,const char *direction,const char *operation){
    return copy(json(A(get(row,"object_key"),get(row,"scope_id"),get(row,"connection_id"),txt(direction),txt(operation))));
}

static J grants(J keys){
    J result=obj();
    char *marks=alloc(2*len(keys)+1);
    each(keys,i){marks[i*2]='?';marks[i*2+1]=i+1==len(keys)?0:',';}
    for(int mappings=0;mappings<2;mappings++){
        const char *statement=fmt("SELECT p.scope_id,p.connection_id,c.connection_key,p.direction,p.operation,p.object_key,"
            "p.fields,p.%s FROM %s p JOIN ixl_connections c USING(scope_id,connection_id) "
            "WHERE p.object_key IN (%s) ORDER BY p.scope_id,c.connection_key,p.direction,p.operation",
            mappings?"format":"record_filter",mappings?"ixl_rest_mappings":"ixl_permissions",marks);
        J items=query_args(sql,statement,keys);
        each(items,i){
            J row=at(items,i);
            const char *key=route_key(row,val(row,"direction"),val(row,"operation"));
            J grant=get(result,key);
            if(!grant){
                grant=adm_clean(row,"object_key scope_id connection_id connection_key direction operation");
                put(result,key,grant);
            }
            if(mappings){
                put(grant,"mapped",adm_keys(get(apiUnpack(row),"fields")));
                put(grant,"format",get(row,"format"));
            }else{
                put(grant,"fields",adm_decoded(row,"fields"));
                put(grant,"filters",predicate(adm_decoded(row,"record_filter")));
            }
        }
    }
    return result;
}

J adm_routes(J objects){
    J routes=grants(apiKeys(objects));
    apiEachObject(routes,key,grant){
        (void)key;
        J object=get(objects,val(grant,"object_key")),report=get(object,"report"),ratings=get(report,"fields");
        const char *dir=val(grant,"direction"),*op=val(grant,"operation");
        J allowed=get(grant,"fields"),filters=get(grant,"filters");
        if(eq(dir,"outbound")||eq(op,"export")){
            J read=get(routes,route_key(grant,"inbound","read"));
            filters=apiUnion(filters,get(read,"filters"));
            allowed=apiIntersection(allowed,get(read,"fields"));
        }
        J relevant=apiUnion(apiUnion(allowed,filters),get(grant,"mapped"));
        if(adm_in(op,"create update delete")){
            J rule=apiOps(get(object,"definition"),op);
            relevant=apiUnion(relevant,apiUnion(get(rule,"expected"),get(rule,"expectedOnChange")));
        }
        J matched=apiIntersection(apiKeys(ratings),relevant);
        bool direct=adm_in(val(report,"dependency"),"table identity relations")||
            (yes(get(report,"required"))&&eq(op,"create")&&eq(dir,"inbound"));
        if(!direct&&!len(matched))continue;
        const char *severity="compatible";
        each(matched,i)severity=adm_severity(severity,val(ratings,str(at(matched,i))));
        push(get(report,"connections"),O("scope_id",get(grant,"scope_id"),"connection",get(grant,"connection_key"),
            "direction",get(grant,"direction"),"operation",get(grant,"operation"),"fields",matched,
            "status",direct?get(report,"status"):txt(severity),"filter",boolean(len(apiIntersection(matched,filters))>0),
            "format",get(grant,"format")));
    }
    return objects;
}
