#include "api.h"
#define SIGNED "Idempotency-Key Content-Digest Signature-Input Signature"
static J header(const char *name){return O("$ref",txt(fmt("#/components/headers/%s",name)));}
static J parameters(const char *names){
    J params=arr(),keys=apiWords(names);
    each(keys,i)push(params,apiParameter(str(at(keys,i))));
    return params;
}

J apiRoute(J spec,const char *verb,const char *path,const char *name,J schema,const char *params){
    J entries=parameters(params),responses=obj();
    J op=O("operationId",txt(name),"parameters",entries,"responses",responses);
    apiEachObject(get(get(spec,"components"),"responses"),code,v){
        (void)v;
        put(responses,code+5,O("$ref",txt(fmt("#/components/responses/%s",code))));
    }
    if(eq(verb,"get"))put(responses,"200",O("description",txt("OK"),"content",apiContent(schema)));
    else{
        if(schema)put(op,"requestBody",O("required",boolean(true),"content",apiContent(schema)));
        if(!apiIn("Idempotency-Key",params))push(entries,apiParameter("Idempotency-Key"));
        J headers=O("Location",header("Location"),"Retry-After",header("Retry-After"));
        put(responses,"202",O("description",txt("Durably recorded"),"headers",headers,"content",apiContent(apiRef("RequestResult"))));
    }
    J paths=get(spec,"paths");
    if(!get(paths,path))put(paths,path,obj());
    put(get(paths,path),verb,op);
    return op;
}

static void webhook(J spec,const char *name,J schema){
    J op=O("parameters",parameters(SIGNED),"requestBody",O("required",boolean(true),"content",apiContent(schema)),
        "responses",O("2XX",O("description",txt("Accepted by recipient"))));
    put(get(spec,"webhooks"),name,O("post",op));
}

static void finish(J spec,J destination){
    J schemas=get(get(spec,"components"),"schemas"),status=get(schemas,"RequestResult");
    J items=get(spec,"items"),published=get(spec,"published"),received=get(spec,"received");
    if(len(items)){
        apiRoute(spec,"get","/exports","listExports",apiPage(apiRef("Export")),"limit cursor");
        apiRoute(spec,"get","/exports/{batch_id}","getExport",apiRef("Export"),"batch_id");
        apiRoute(spec,"get","/exports/{batch_id}/items","exportItems",apiPage(O("anyOf",items)),"batch_id limit cursor");
    }else{
        json_object_object_del(schemas,"Export");
        json_object_object_del(get(status,"properties"),"batch_id");
    }
    if(len(published)&&(get(destination,"destination")||get(destination,"topic_arn")))webhook(spec,"outbound",O("oneOf",published));
    if(len(received))apiRoute(spec,"post","/webhooks/inbound","receiveEvent",O("oneOf",received),SIGNED);
    if(len(received)||len(items)){
        apiRoute(spec,"get","/requests/{request_id}","requestStatus",apiRef("RequestResult"),"request_id");
        if(get(destination,"callback")){
            J props=apiMerge(get(status,"properties"),O("delivery_id",apiRef("Identifier")));
            webhook(spec,"result",apiObject(props,apiUnion(get(status,"required"),A(txt("delivery_id")))));
        }
    }else json_object_object_del(schemas,"RequestResult");
    if(!len(get(spec,"webhooks")))json_object_object_del(spec,"webhooks");
    json_object_object_del(spec,"items");
    json_object_object_del(spec,"received");
    json_object_object_del(spec,"published");
}

static J baseContract(void){
    J components=decode(file_text(fmt("%s/contracts/http.json",root)));
    if(!get(components,"schemas"))fail(503,"contract-unavailable");
    J errors=O("400",txt("Syntax error"),"401",txt("Authentication required"),"403",txt("Operation denied"),
        "404",txt("Unknown resource"),"409",txt("Conflict"),"413",txt("Payload too large"),"422",txt("Invalid command"),
        "429",txt("Rate limit"),"503",txt("Service unavailable"));
    J responses=obj();
    apiEachObject(errors,code,message){
        J item=O("description",message,"content",O("application/problem+json",O("schema",apiRef("Problem"))));
        if(apiIn(code,"429 503"))put(item,"headers",O("Retry-After",header("Retry-After")));
        put(responses,fmt("Error%s",code),item);
    }
    put(components,"responses",responses);
    J spec=O("openapi",txt("3.1.1"),"jsonSchemaDialect",txt("https://spec.openapis.org/oas/3.1/dialect/base"),
        "info",O("title",txt("Duavia IXL"),"version",txt("1")),"security",A(O("bearer",arr())),"servers",A(O("url",txt("/api"))),
        "components",components,"paths",obj(),"webhooks",obj(),"items",arr(),"published",arr(),"received",arr());
    apiRoute(spec,"get","/openapi.json","contract",O("type",txt("object")),"");
    return spec;
}

J apiContract(const char *scope,const char *conn){
    J s=txt(scope),c=txt(conn),spec=baseContract();
    J destination=one(sql,"SELECT destination,callback,topic_arn,queue_url FROM ixl_connections WHERE scope_id=? AND connection_id=? AND status='active'",s,c);
    if(!destination)fail(403,"denied");
    J grants=rows(sql,"SELECT p.object_key,p.operation,p.direction,p.fields,p.masks,p.record_filter FROM ixl_permissions p "
        "JOIN ixl_objects o USING(object_key) WHERE p.scope_id=? AND p.connection_id=? AND o.status='active' ORDER BY p.object_key",s,c);
    J grouped=obj();
    each(grants,i){
        J row=at(grants,i);
        const char *key=val(row,"object_key");
        if(!get(grouped,key))put(grouped,key,obj());
        put(get(grouped,key),fmt("%s.%s",val(row,"direction"),val(row,"operation")),row);
    }
    apiEachObject(grouped,key,rules){
        J def=apiDefinition(sql,key),mapped=obj();
        J routes=rows(sql,"SELECT object_key,direction,operation,method,path,fields,format,root FROM ixl_rest_mappings "
            "WHERE scope_id=? AND connection_id=? AND object_key=?",s,c,txt(key));
        each(routes,i){
            J row=at(routes,i);
            put(mapped,fmt("%s.%s",val(row,"direction"),val(row,"operation")),apiUnpack(row));
        }
        apiObjectRoutes(spec,def,rules,mapped,destination);
    }
    finish(spec,destination);
    return spec;
}
