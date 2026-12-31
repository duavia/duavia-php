#include "api.h"

#define SCHEMA(x) require((x),"invalid-ngds-schema")

static void checkRefs(J schema,J node,int depth){
    SCHEMA(depth<=64);
    if(apiArray(node)){each(node,i)checkRefs(schema,at(node,i),depth+1);}
    if(apiMap(node)){
        apiEachObject(node,k,v){
            if(apiIn(k,"$ref $recursiveRef $dynamicRef"))SCHEMA(apiString(v)&&apiSchemaRef(schema,str(v)));
            else checkRefs(schema,v,depth+1);
        }
    }
}

static void visit(J schema,J node,J columns,const char *path,bool mandatory,int depth,int *budget){
    SCHEMA(apiMap(node)&&depth<=64&&strlen(path)<=512&&--*budget>0);
    if(get(node,"$ref")){
        visit(schema,apiSchemaRef(schema,val(node,"$ref")),columns,path,mandatory,depth+1,budget);
        return;
    }
    J props=get(node,"properties"),all=get(node,"allOf");
    if(!len(props)&&!len(all)){
        SCHEMA(*path&&len(get(columns,"kinds"))<4096);
        J kind=get(node,"type");
        if(apiArray(kind)){
            J options=kind;kind=NULL;
            each(options,i)if(!eq(str(at(options,i)),"null")){kind=at(options,i);break;}
        }
        put(get(columns,"kinds"),path,kind);
        if(mandatory)put(get(columns,"needed"),path,boolean(true));
        return;
    }
    if(all)SCHEMA(apiArray(all));
    each(all,i)visit(schema,at(all,i),columns,path,mandatory,depth+1,budget);
    apiEachObject(props,k,v){
        SCHEMA(apiPattern("^[A-Za-z_][A-Za-z0-9_-]*$",k));
        const char *next=*path?fmt("%s.%s",path,k):k;
        int count=1;
        for(const char *p=next;*p;p++)if(*p=='.')count++;
        SCHEMA(count<=16);
        visit(schema,v,columns,next,mandatory&&contains(get(node,"required"),k),depth+1,budget);
    }
}

J apiColumns(J schema){
    int budget=16384;
    J result=O("kinds",obj(),"needed",obj());
    visit(schema,schema,result,"",true,0,&budget);
    SCHEMA(len(get(result,"kinds"))>0);
    return result;
}

static J ngds(J schema){
    SCHEMA(apiString(schema)&&len(schema)<=524288);
    J model=apiParse(str(schema));
    SCHEMA(apiMap(model));
    checkRefs(model,model,0);
    return model;
}

J apiDescribe(J schema){
    J model=ngds(schema),columns=apiColumns(model);
    const char *title=val(model,"title");
    if(apiChars(title)>96){
        const unsigned char *p=(const unsigned char *)title;
        size_t n=0;
        for(;*p;p++)if((*p&192)!=128&&++n>96)break;
        title=str(bytes(title,(size_t)(p-(const unsigned char *)title)));
    }
    return O("label",txt(fmt("ACORD NGDS · %s",*title?title:"JSON Schema")),"media",txt("application/json"),
        "fields",apiKeys(get(columns,"kinds")),"required",apiKeys(get(columns,"needed")));
}

J apiInsuranceData(J mapping,J data,bool inbound){
    const char *format=val(mapping,"format");
    J schema=eq(format,"ngds")?ngds(get(mapping,"schema")):get(get(apiInsuranceModels(),format),"schema");
    J kinds=get(apiColumns(schema),"kinds"),output=obj();
    apiEachObject(get(mapping,"fields"),key,path){
        char *name=copy(str(path)),*last=strrchr(name,'.');
        J parent=data;
        if(last){*last++=0;parent=apiGetPath(data,name);name=last;}
        if(!has(parent,name))continue;
        J item=get(parent,name);
        if(inbound){
            if(apiArray(item)||apiMap(item)||json_object_is_type(item,json_type_double))item=txt(json(item));
            put(output,key,item);
        }else if(apiString(item)&&apiIn(val(kinds,str(path)),"array object number integer")){
            put(parent,name,apiParse(str(item)));
        }
    }
    require(apiSchemaValidate(schema,data),"invalid-ngds-document");
    return inbound?output:data;
}
