#include "partner.h"
#include <curl/curl.h>

static J matching(J items,const char *direction,const char *op){
    each(items,i){
        J entry=at(items,i);
        if(apiIs(entry,"direction",direction)&&apiIs(entry,"operation",op))return entry;
    }
    return NULL;
}

static J payload(J sample,const char *name){
    J raw=get(sample,name);
    require(apiString(raw)&&len(raw)<=16384,"invalid-document");
    J data=apiJSON(str(raw),len(raw));
    require(apiMap(data),"invalid-document");
    return data;
}

static J outbound_preview(J mapping,J data,J read,const char *destination){
    J id=get(data,"id"),route=get(get(mapping,"compiled"),"route"),body=NULL;
    require(apiID(id,160),"invalid-id");
    const char *path=str(at(route,0));
    if(len(route)==2){
        require(!eq(str(id),".")&&!eq(str(id),".."),"invalid-id");
        char *encoded=curl_easy_escape(NULL,str(id),0);
        require(encoded!=NULL,"invalid-id");
        defer(curl_free,encoded);
        path=fmt("%s%s%s",path,encoded,str(at(route,1)));
    }
    if(!apiIs(mapping,"method","DELETE")){
        J encoded=apiEncode(mapping,apiApplyMasks(get(read,"masks"),data));
        size_t size=0;
        unsigned char *raw=unbase64(val(encoded,"body"),&size);
        body=apiJSON(raw,size);
    }
    return O("url",txt(fmt("%s%s",partner_base(destination),path)),"method",get(mapping,"method"),"body",body);
}

static J try_case(J actor,J def,J sample,J grants,J links,const char *destination){
    const char *dir=val(sample,"direction"),*op=val(sample,"operation");
    J grant=matching(grants,dir,op),route=matching(links,dir,op),read=matching(grants,"inbound","read");
    if(!grant)fail(403,"denied");
    J selected=A(grant);
    if(read&&read!=grant)push(selected,read);
    J input=O("definition",def,"object_key",get(def,"key"),"direction",txt(dir),"operation",txt(op),"grants",selected);
    J data=payload(sample,"data");
    if(eq(dir,"outbound")){
        require(apiSubset(apiKeys(data),get(grant,"fields"))&&get(data,"id"),"fields-denied");
        put(input,"current",clone(data));
    }else if(eq(op,"read")){
        put(input,"fields",apiKeys(data));
        put(input,"list",boolean(true));
    }else{
        J extracted=apiExtract(get(get(route,"compiled"),"tree"),data);
        J values=apiTransform(route,extracted,def);
        if(!eq(op,"create")||has(values,"id")){
            require(apiID(get(values,"id"),160),"invalid-id");
            put(input,"external_id",get(values,"id"));
            json_object_object_del(values,"id");
        }
        put(input,"data",values);
        put(input,"current",payload(sample,"current"));
        put(input,"expected",payload(sample,"expected"));
    }
    J rule=get(grant,"record_filter");
    if(rule&&get(input,"current"))put(get(input,"current"),"duaviaOwner",get(rule,"value"));
    J result=apiSimulate(val(actor,"scope"),input);
    if(!apiIs(result,"status","allowed"))return O("actual",txt(apiIs(result,"status","conflict")?"conflict":"deny"),
        "code",get(result,"code"),"preview",NULL);
    J value=eq(dir,"outbound")?outbound_preview(route,data,read,destination):get(result,"preview");
    return O("actual",txt("allow"),"code",txt("ok"),"preview",value);
}

static J scenario(J actor,J def,J sample,J grants,J links,const char *destination){
    jmp_buf h,*old=handler;
    handler=&h;
    if(setjmp(h)){
        handler=old;
        if(error_status>=500)fail(error_status,error_code);
        return O("actual",txt("deny"),"code",txt(error_code),"preview",NULL);
    }
    J result=try_case(actor,def,sample,grants,links,destination);
    handler=old;
    return result;
}

static const char *pair(J route){
    return fmt("%s:%s",val(route,"direction"),val(route,"operation"));
}

bool partner_report(J actor,J def,J item,J grants,J links,const char *destination,J results){
    J cases=get(item,"scenarios"),covered=obj();
    require(apiArray(cases)&&len(cases)>0&&len(cases)<=32,"ai-scenarios");
    bool passed=true;
    each(cases,i){
        J sample=at(cases,i);
        require(apiID(get(sample,"title"),200)&&apiIn(val(sample,"outcome"),"allow deny conflict"),"ai-scenarios");
        J result=scenario(actor,def,sample,grants,links,destination);
        if(apiIs(result,"actual","allow"))put(covered,pair(sample),boolean(true));
        if(!apiIs(result,"actual",val(sample,"outcome")))passed=false;
        put(result,"title",get(sample,"title"));
        put(result,"outcome",get(sample,"outcome"));
        push(results,result);
    }
    each(grants,i)if(!has(covered,pair(at(grants,i))))passed=false;
    return passed;
}
