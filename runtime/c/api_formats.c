#include "api.h"
#include <strings.h>

static size_t members(J node,int depth){
    if(depth>128)fail(400,"invalid-json");
    size_t n=0;
    if(apiMap(node)){
        apiEachObject(node,k,v){(void)k;n+=1+members(v,depth+1);}
    }else if(apiArray(node)){
        each(node,i)n+=members(at(node,i),depth+1);
    }else if(apiString(node)&&len(node)!=strlen(str(node)))fail(400,"invalid-json");
    else if(json_object_is_type(node,json_type_double)&&strpbrk(str(node),"INa"))fail(400,"invalid-json");
    return n;
}

J apiParse(const char *text){
    J value=decode(text);
    if(!value&&!eq(text,"null"))fail(400,"invalid-json");
    size_t count=0;
    bool quoted=false;
    for(const char *p=text;*p;p++){
        if(*p=='"' )quoted=!quoted;
        else if(quoted&&*p=='\\'&&p[1])p++;
        else if(!quoted&&*p==':')count++;
    }
    if(count!=members(value,0))fail(400,"duplicate-key");
    return value;
}

J apiJSON(const void *raw,size_t size){
    if(!raw||!size||size>16777216||memchr(raw,0,size))fail(400,"invalid-json");
    J result=apiParse(str(bytes(raw,size)));
    if(!apiMap(result)&&!apiArray(result))fail(400,"invalid-json");
    return result;
}

const char *apiMedia(const char *format){
    if(eq(format,"msgpack"))return "application/msgpack";
    if(apiIn(format,"xml epcisxml isodoc peppoldoc peppolcredit peppol pain001"))return "application/xml";
    if(eq(format,"fhirxml"))return "application/fhir+xml";
    if(apiIn(format,"fhirjson fhirpatient fhirorg fhirpractitioner"))return "application/fhir+json";
    if(apiIn(format,"epcisdoc epcis epcisobject"))return "application/ld+json";
    return "application/json";
}

J apiDecodeBody(J mapping,J def,const unsigned char *raw,size_t size,const char *media){
    const char *format=val(mapping,"format"),*expected=apiMedia(format);
    media+=strspn(media," \t");
    size_t end=strcspn(media,";");
    while(end&&(media[end-1]==' '||media[end-1]=='\t'))end--;
    const char *mime=str(bytes(media,end));
    bool ok=!strcasecmp(expected,mime);
    if(!ok&&eq(format,"fhirxml"))ok=!strcasecmp(mime,"application/xml");
    if(!ok&&apiIn(expected,"application/fhir+json application/ld+json"))ok=!strcasecmp(mime,"application/json");
    if(!ok)fail(415,"mapped-content-type");
    if(eq(format,"xml"))return apiReadXML(mapping,def,raw,size);
    if(eq(format,"msgpack"))return apiUnpackBinary(raw,size);
    if(apiIn(format,"ixl json")){
        J value=apiJSON(raw,size);
        if(!apiMap(value))fail(400,"invalid-json");
        return value;
    }
    return apiProfileRead(mapping,raw,size);
}

J apiWriteBody(J mapping,J projected){
    const char *format=val(mapping,"format");
    if(apiIn(format,"json ixl"))return txt(json(projected));
    if(eq(format,"xml"))return apiWriteXML(val(mapping,"root"),projected);
    if(eq(format,"msgpack"))return apiPack(projected);
    return apiProfileWrite(mapping,projected);
}
