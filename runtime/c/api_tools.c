#include "api.h"

J apiNext(const char *scope,const char *conn,J context,J value){
    if(!value)return NULL;
    return txt(seal(json(A(A(txt(scope),txt(conn)),context,value))));
}

J apiCursor(const char *scope,const char *conn,J context,J tokenValue){
    if(!tokenValue)return NULL;
    jmp_buf h,*old=handler;
    handler=&h;
    if(setjmp(h)){handler=old;fail(400,"invalid-cursor");}
    J record=decode(unseal(str(tokenValue)));
    handler=old;
    if(!apiArray(record)||len(record)!=3||!json_object_equal(at(record,0),A(txt(scope),txt(conn)))||
        !json_object_equal(at(record,1),context))fail(400,"invalid-cursor");
    return at(record,2);
}

static const char *baseName(J ref){
    const char *path=val(ref,"$ref"),*end=strrchr(path,'/');
    return end?end+1:path;
}

static J localSchema(J item,J schemas,J defs){
    if(apiArray(item)){
        J out=arr();
        each(item,i)push(out,localSchema(at(item,i),schemas,defs));
        return out;
    }
    if(!apiMap(item))return item;
    if(get(item,"$ref")){
        const char *key=baseName(item);
        if(!has(defs,key)){
            put(defs,key,obj());
            put(defs,key,localSchema(get(schemas,key),schemas,defs));
        }
        return O("$ref",txt(fmt("#/$defs/%s",key)));
    }
    J result=obj();
    apiEachObject(item,k,v){put(result,k,localSchema(v,schemas,defs));}
    return result;
}

static J arguments(J op,J components,bool sandbox){
    J props=obj(),required=arr(),params=get(op,"parameters"),schemas=get(components,"schemas");
    each(params,i){
        J p=at(params,i);
        if(get(p,"$ref"))p=get(get(components,"parameters"),baseName(p));
        const char *name=val(p,"name");
        if(sandbox&&apiIn(name,"cursor Idempotency-Key"))continue;
        if(eq(name,"Idempotency-Key"))name="idempotency_key";
        J schema=get(p,"schema");
        if(eq(name,"IXL-Expected")){name="expected";schema=get(schema,"contentSchema");}
        if(get(p,"content"))schema=get(get(get(p,"content"),"application/json"),"schema");
        put(props,name,schema);
        if(yes(get(p,"required")))push(required,txt(name));
    }
    if(get(op,"requestBody")){
        J body=get(get(get(get(op,"requestBody"),"content"),"application/json"),"schema");
        J command=get(schemas,baseName(body));
        props=apiMerge(props,get(command,"properties"));
        required=apiUnion(required,get(command,"required"));
    }
    J defs=obj(),result=localSchema(apiObject(props,required),schemas,defs);
    if(len(defs))put(result,"$defs",defs);
    return result;
}

J apiTools(J spec,bool sandbox){
    J out=obj();
    apiEachObject(get(spec,"paths"),path,methods){
        if(strncmp(path,"/objects/",9)&&(sandbox||!eq(path,"/requests/{request_id}")))continue;
        apiEachObject(methods,verb,op){
            bool read=eq(verb,"get");
            const char *method=read?"GET":eq(verb,"patch")?"PATCH":eq(verb,"delete")?"DELETE":"POST";
            J hints=O("readOnlyHint",boolean(read),"destructiveHint",boolean(apiIn(verb,"patch delete")),
                "idempotentHint",boolean(true),"openWorldHint",boolean(!read));
            J input=arguments(op,get(spec,"components"),sandbox);
            put(out,val(op,"operationId"),O("name",get(op,"operationId"),"description",txt(fmt("%s /api%s",method,path)),
                "annotations",hints,"inputSchema",input));
        }
    }
    return out;
}
