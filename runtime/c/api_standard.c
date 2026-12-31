#include "api.h"

static J catalogue(const char *name){
    const char *data=file_text(fmt("%s/standards/%s",root,name));
    if(!strncmp(data,"\xef\xbb\xbf",3))data+=3;
    json_tokener *reader=json_tokener_new_ex(256);
    if(!reader)fail(503,"memory");
    J schema=own(json_tokener_parse_ex(reader,data,(int)strlen(data)+1));
    json_tokener_free(reader);
    if(!apiMap(schema))fail(503,"schema-unavailable");
    return schema;
}

static J fhir(J data){
    J schema=catalogue("fhir/fhir.schema.json"),types=get(schema,"oneOf");
    const char *kind=val(data,"resourceType");
    require(apiPattern("^[A-Za-z][A-Za-z0-9]*$",kind),"invalid-fhir-resource");
    const char *ref=fmt("#/definitions/%s",kind);
    bool found=false;
    each(types,i)if(apiIs(at(types,i),"$ref",ref)){found=true;break;}
    J check=O("definitions",get(schema,"definitions"),"$ref",txt(ref));
    require(found&&apiSchemaValidate(check,data),"invalid-fhir-resource");
    return get(data,"id");
}

static J roster(J data){
    const char *services[]={"rostering","gradebook","resource"};
    J keys=apiKeys(data);
    const char *key=str(at(keys,0));
    for(int i=0;i<3;i++){
        J schema=catalogue(fmt("oneroster-%s.json",services[i])),refs=get(schema,"anyOf");
        each(refs,j){
            J descriptor=at(refs,j);
            J definition=apiSchemaRef(schema,val(descriptor,"$ref"));
            if(!has(get(definition,"properties"),key))continue;
            J test=O("definitions",get(schema,"definitions"),"$ref",get(descriptor,"$ref"));
            if(apiSchemaValidate(test,data))return len(data)==1?get(get(data,key),"sourcedId"):NULL;
        }
    }
    fail(422,"invalid-oneroster-document");
}

J apiStandard(const char *format,J raw){
    require(len(raw)>0&&len(raw)<=1048576,"profile-size");
    if(apiIn(apiMedia(format),"application/xml application/fhir+xml")){
        const char *id=apiStandardXML(format,raw);
        return id&&*id?txt(id):NULL;
    }
    J data=apiJSON(str(raw),len(raw));
    require(apiMap(data)&&len(data),"profile-fields");
    if(eq(format,"fhirjson"))return fhir(data);
    if(eq(format,"rosterdoc"))return roster(data);
    require(eq(format,"epcisdoc"),"invalid-format");
    require(apiSchemaValidate(catalogue("epcis-2.0.json"),data),"invalid-epcis-document");
    return get(data,apiIn(val(data,"type"),"EPCISDocument EPCISQueryDocument")?"id":"eventID");
}
