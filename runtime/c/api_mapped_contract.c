#include "api.h"

static J fieldShape(J field,J rule,bool inbound){
    if(!rule)return apiField(field,true);
    const char *op=val(rule,"op");
    J types=A(txt("string")),schema=obj();
    if(apiIn(op,"join split")){
        types=A(txt("array"));
        put(schema,"maxItems",integer(4096));
        put(schema,"items",O("type",eq(op,"join")?apiWords("string number boolean"):txt("string")));
    }else if(inbound&&apiIn(op,"formula currency if concat")){
        push(types,txt("number"));
        if(apiIn(op,"if concat"))push(types,txt("boolean"));
    }
    if(yes(get(field,"nullable")))push(types,txt("null"));
    put(schema,"type",types);
    return schema;
}

static J payloadTree(J tree,J columns,J mapping,J required){
    J props=obj(),keys=arr();
    apiEachObject(tree,part,v){
        if(apiMap(v)){
            J child=payloadTree(v,columns,mapping,required);
            put(props,part,child);
            if(get(child,"required"))push(keys,txt(part));
        }else{
            const char *k=str(v);
            put(props,part,fieldShape(get(columns,k),get(get(mapping,"transforms"),k),apiIs(mapping,"direction","inbound")));
            if(contains(required,k))push(keys,txt(part));
        }
    }
    return apiObject(props,keys);
}

J apiMappedPayload(J columns,J mapping,J paths,J need,J rule){
    const char *format=val(mapping,"format"),*mime=apiMedia(format);
    J schema;
    if(apiIn(format,"json xml msgpack ixl")){
        schema=payloadTree(apiTree(paths),columns,mapping,need);
        if(eq(format,"xml"))put(schema,"xml",O("name",get(mapping,"root")));
        if(eq(format,"ixl")){
            J old=obj(),required=arr(),mandatory=get(rule,"expected");
            J names=apiUnion(mandatory,get(rule,"expectedOnChange"));
            each(names,i){
                const char *name=str(at(names,i));
                if(!get(paths,name))continue;
                put(old,val(paths,name),apiField(get(columns,name),true));
                if(contains(mandatory,name))push(required,get(paths,name));
            }
            schema=apiEventShape(val(mapping,"object_key"),val(mapping,"operation"),schema,len(old)?apiObject(old,required):NULL);
        }
    }else schema=apiProfileSchema(mapping,paths,need);
    J content=O(mime,O("schema",schema));
    if(apiIs(mapping,"direction","inbound")){
        if(eq(format,"fhirxml"))put(content,"application/xml",O("schema",schema));
        if(apiIn(mime,"application/fhir+json application/ld+json"))put(content,"application/json",O("schema",schema));
    }
    return O("required",boolean(true),"content",content);
}

void apiMappedHook(J spec,const char *name,J columns,J mapping,J rule){
    const char *method=val(mapping,"method");
    J methods=O("POST",txt("post"),"PUT",txt("put"),"PATCH",txt("patch"),"DELETE",txt("delete"));
    require(has(methods,method),"invalid-method");
    J op=O("parameters",A(apiParameter("Idempotency-Key")),"security",A(O("bearer",arr())),
        "responses",O("2XX",O("description",txt("Accepted by recipient"))));
    if(!eq(method,"DELETE")){
        J paths=get(mapping,"fields");
        J body=apiMappedPayload(columns,mapping,paths,apiKeys(paths),rule);
        put(op,"requestBody",body);
        const char *connector=val(mapping,"connector");
        if(*connector){
            put(op,"x-connector",txt(connector));
            if(eq(connector,"salesforce"))json_object_object_del(op,"parameters");
            J media=get(get(body,"content"),"application/json"),data=get(media,"schema"),scheme=NULL;
            J props=get(data,"properties");
            if(!get(data,"required"))put(data,"required",arr());
            if(eq(connector,"sap")&&apiIs(mapping,"operation","create")){
                put(props,"BusinessPartnerCategory",O("const",txt("2")));
                push(get(data,"required"),txt("BusinessPartnerCategory"));
            }
            if(eq(connector,"shopify")){
                if(apiIs(mapping,"operation","update")){
                    put(props,"id",O("type",txt("string")));push(get(data,"required"),txt("id"));
                }
                J variables=apiObject(O("input",data),A(txt("input")));
                put(media,"schema",apiObject(O("query",O("type",txt("string")),"variables",variables),apiWords("query variables")));
                scheme=O("type",txt("apiKey"),"in",txt("header"),"name",txt("X-Shopify-Access-Token"));
            }
            if(eq(connector,"woocommerce"))scheme=O("type",txt("http"),"scheme",txt("basic"));
            if(scheme){
                put(get(get(spec,"components"),"securitySchemes"),connector,scheme);
                put(op,"security",A(O(connector,arr())));
            }
        }
    }
    put(get(spec,"webhooks"),fmt("%s.mapped",name),O(val(methods,method),op));
}
