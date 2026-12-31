#include "partner.h"

static J review(const char *name,J actor,J body,const char *endpoint){
    if(!exists(name)||!apiBool(get(body,"confirmed"))||!yes(get(body,"confirmed")))fail(409,"review-required");
    J saved=decode(unseal(load(name)));
    if(!apiID(get(body,"ticket"),96)||!apiIs(saved,"ticket",val(body,"ticket"))||!apiIs(saved,"admin",val(actor,"admin"))||
        !apiIs(saved,"login",val(body,"user"))||!apiIs(saved,"endpoint",endpoint)||num(get(saved,"expires"))<=time(NULL))
        fail(409,"partner-expired");
    return saved;
}

static void check_item(DB *db,J def,J request,J spec,J keys,bool single){
    const char *key=adm_string(def,"key");
    require(valid_key(key)&&!has(keys,key)&&!*val(get(get(def,"identity"),"tenant"),"column")&&
        len(get(def,"relations"))<=7,"ai-selection");
    put(keys,key,boolean(true));
    J prior=one(db,"SELECT status,draft,definition FROM ixl_objects WHERE object_key=?",txt(key));
    if(prior&&(!apiIs(prior,"status","paused")||get(prior,"draft")||get(prior,"definition")))fail(409,"partner-changed");
    if(single){
        require(apiIs(request,"object_key",key)&&len(get(def,"operations"))==1&&!yes(get(def,"writesConfirmed"))&&
            len(get(apiOps(def,"read"),"fields"))>1,"partner-read-only");
        J items=get(def,"fields");
        each(items,i){
            J f=at(items,i);
            require(yes(get(f,"readOnly"))&&!get(f,"target")&&!get(f,"calc"),"partner-read-only");
        }
    }else require(apiIs(spec,"mode",val(request,"access")),"partner-owner");
}

J partner(J actor,const char *action,J body){
    adm_role(actor,"Admin",true);
    require(apiIn(action,"partnerPlan partnerApply integrationPlan integrationApply"),"action");
    DB *db=connect_db(config,adm_login(body));
    bool single=!strncmp(action,"partner",7),activate=apiIn(action,"partnerApply integrationApply");
    const char *user=val(actor,"admin"),*endpoint=val(config,"apiOrigin");
    const char *name=fmt("review-integration-%s",md5hex(user,strlen(user)));
    if(single){
        const char *key=adm_string(body,"object_key");
        require(valid_key(key),"object-key");
        name=fmt("review-partner-%s",key);
        endpoint=fmt("%s/api/objects/%s",endpoint,key);
    }
    J saved=activate?review(name,actor,body,endpoint):NULL;
    J request=activate?get(saved,"request"):body;
    const char *partnerName=adm_string(request,"partner"),*destination=adm_string(request,"destination");
    require(apiID(get(request,"partner"),96)&&apiPattern("^\\S(?:.*\\S)?$",partnerName),"partner-invalid");
    if(one(db,"SELECT connection_id FROM ixl_connections WHERE scope_id=? AND connection_key=?",get(actor,"scope"),txt(partnerName)))
        fail(409,"partner-exists");
    J items=get(request,"objects");
    if(single)items=A(O("definition",get(request,"compiledObject"),"ownership",get(request,"ownership")));
    require(apiArray(items)&&len(items)>0&&len(items)<=8,"ai-selection");
    J metadata=get(config,"source")?source_catalog(get(config,"source"),false):catalog(db);
    J report=O("partner",txt(partnerName),"endpoint",txt(endpoint),"destination",get(request,"destination"));
    J reports=arr(),objects=arr(),plans=arr(),keys=obj();
    bool valid=true,outbound=false;
    each(items,i){
        J item=at(items,i),def=get(item,"definition"),spec=get(item,"ownership");
        check_item(db,def,request,spec,keys,single);
        J plan=plan_object(db,metadata,def),key=get(def,"key");
        J rule=partner_owner(db,metadata,def,spec,partnerName),grants=arr(),links=arr();
        partner_grants(def,item,rule,destination,grants,links);
        each(links,j)if(apiIs(at(links,j),"direction","outbound"))outbound=true;
        push(plans,plan);
        J preview=clone(get(plan,"preview"));
        push(objects,O("key",key,"grants",grants,"links",links,"schema",get(plan,"schema"),"ddl",get(preview,"ddl")));
        json_object_object_del(preview,"contract");
        put(preview,"object_key",key);
        if(single){
            report=apiMerge(report,preview);
            put(report,"fields",get(at(grants,0),"fields"));
            J owner=clone(spec);
            if(rule)put(owner,"value",txt(val(rule,"value")));
            put(report,"ownership",owner);
        }else if(!activate){
            J results=arr();
            bool passed=partner_report(actor,def,item,grants,links,destination,results);
            valid=valid&&passed;
            put(preview,"passed",boolean(passed));
            put(preview,"results",results);
            put(preview,"grants",grants);
            push(reports,preview);
        }
    }
    require(outbound==(*destination!=0),"invalid-endpoint");
    if(activate){
        if(!json_object_equal(objects,get(saved,"objects")))fail(409,"partner-changed");
        erase(name);
        return partner_activate(db,actor,body,request,plans,objects,endpoint,single);
    }
    if(!single)put(report,"objects",reports);
    if(valid){
        J ticket=txt(token()),input=clone(request);
        json_object_object_del(input,"user");
        json_object_object_del(input,"password");
        json_object_object_del(input,"token");
        put(report,"ticket",ticket);
        J doc=O("ticket",ticket,"admin",txt(user),"login",get(body,"user"),"endpoint",txt(endpoint),
            "expires",integer(time(NULL)+600),"request",input,"objects",objects);
        save(name,seal(json(doc)));
    }
    return report;
}
