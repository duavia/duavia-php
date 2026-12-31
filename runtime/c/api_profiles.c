#include "api.h"

static J documents(void){
    return O("fhirjson",txt("HL7 FHIR R4 · JSON"),"fhirxml",txt("HL7 FHIR R4 · XML"),"isodoc",txt("ISO 20022"),
        "epcisdoc",txt("GS1 EPCIS 2.0 · JSON-LD"),"epcisxml",txt("GS1 EPCIS 2.0 · XML"),"rosterdoc",txt("OneRoster 1.2 · REST/JSON"),
        "peppoldoc",txt("Peppol BIS Billing 3 · UBL Invoice"),"peppolcredit",txt("Peppol BIS Billing 3 · UBL CreditNote"));
}

static bool insurance(const char *format){return eq(format,"ngds")||!strncmp(format,"ins",3);}
static J descriptor(const char *format,J label,J names,J required){
    return O("label",label,"media",txt(apiMedia(format)),"fields",names,"required",required);
}

J apiProfileCatalog(void){
    J result=O("ixl",descriptor("ixl",txt("Duavia IXL · JSON"),arr(),A(txt("id"))),
        "ngds",descriptor("ngds",txt("ACORD NGDS · JSON Schema"),arr(),arr()));
    J docs=documents(),contracts=apiInsuranceModels(),models=apiMerge(apiRecordModels(),apiPaymentModels());
    {apiEachObject(docs,key,label){
        J entry=descriptor(key,label,apiWords("document documentId"),A(txt("document")));
        put(entry,"document",boolean(true));
        put(result,key,entry);
    }}
    {apiEachObject(contracts,key,model){
        J columns=apiColumns(get(model,"schema"));
        put(result,key,descriptor(key,get(model,"label"),apiKeys(get(columns,"kinds")),apiKeys(get(columns,"needed"))));
    }}
    {apiEachObject(models,key,model){
        put(result,key,descriptor(key,get(model,"label"),get(model,"fields"),get(model,"required")));
    }}
    return result;
}

void apiValidateMapping(DB *db,J mapping){
    J columns=get(mapping,"fields");
    apiTree(columns);
    const char *format=val(mapping,"format");
    if(has(mapping,"connector")||has(mapping,"transforms")){apiTransformCheck(mapping);return;}
    if(apiIn(format,"json xml msgpack"))return;
    require(!apiIs(mapping,"method","DELETE")&&!*val(mapping,"root"),"invalid-format");
    if(eq(format,"ixl")){
        require(apiIs(columns,"id","id"),"invalid-fields");
        apiEachObject(columns,k,v){(void)k;require(!strchr(str(v),'.'),"invalid-fields");}
        return;
    }
    J entry=eq(format,"ngds")?apiDescribe(get(mapping,"schema")):get(apiProfileCatalog(),format);
    require(entry!=NULL,"invalid-format");
    J paths=arr();
    {apiEachObject(columns,k,path){(void)k;push(paths,path);}}
    require(apiSubset(paths,get(entry,"fields")),"invalid-fields");
    bool inbound=apiIs(mapping,"direction","inbound");
    if(!inbound)require(apiSubset(get(entry,"required"),paths),"invalid-fields");
    if(!yes(get(entry,"document")))return;
    if(has(columns,"id"))require(inbound&&apiIs(columns,"id","documentId"),"invalid-fields");
    if(inbound&&apiIs(mapping,"operation","delete"))return;
    J table=apiFields(apiDefinition(db,val(mapping,"object_key")));
    int count=0;
    apiEachObject(columns,k,path){
        if(eq(k,"id"))continue;
        count++;
        J f=get(table,k);
        require(eq(str(path),"document")&&apiIs(f,"type","string")&&!get(f,"mapping"),"invalid-fields");
    }
    require(count==1,"invalid-fields");
}

J apiProfileRead(J mapping,const unsigned char *raw,size_t size){
    const char *format=val(mapping,"format");
    J input=bytes(raw,size),columns=get(mapping,"fields"),values=NULL;
    if(insurance(format))return apiInsuranceData(mapping,apiJSON(raw,size),true);
    if(has(documents(),format)){
        J id=apiStandard(format,input);
        if(has(columns,"id"))require(apiString(id)&&len(id)>0,"missing-document-id");
        values=O("document",input,"documentId",id);
    }else if(apiIn(format,"peppol pain001"))values=apiInvoice(format,NULL,input);
    else values=apiRecordProfile(format,NULL,input);
    J result=obj();
    apiEachObject(columns,k,v){if(has(values,str(v)))put(result,k,get(values,str(v)));}
    return result;
}

J apiProfileWrite(J mapping,J data){
    const char *format=val(mapping,"format");
    if(insurance(format))return txt(json(apiInsuranceData(mapping,data,false)));
    J values=obj();
    apiEachObject(data,k,v){if(v)put(values,k,v);}
    if(has(documents(),format)){
        J raw=get(values,"document");
        require(apiString(raw),"missing-document");
        apiStandard(format,raw);
        return raw;
    }
    if(apiIn(format,"peppol pain001"))return apiInvoice(format,values,NULL);
    return apiRecordProfile(format,values,NULL);
}

static J insuranceShape(J model,J names){
    J output=apiMerge(model,NULL),props=apiMerge(get(model,"properties"),NULL),children=obj();
    J needed=apiUnion(NULL,get(model,"required"));
    each(names,i){
        char *key=copy(str(at(names,i))),*dot=strchr(key,'.');
        if(dot){
            *dot++=0;
            if(!has(children,key))put(children,key,arr());
            push(get(children,key),txt(dot));
        }
        if(!contains(needed,key))push(needed,txt(key));
    }
    apiEachObject(children,k,v){put(props,k,insuranceShape(get(props,k),v));}
    put(output,"properties",props);
    if(len(needed))put(output,"required",needed);
    return output;
}

J apiProfileSchema(J mapping,J paths,J required){
    const char *format=val(mapping,"format");
    J entry=get(apiProfileCatalog(),format),need=apiUnion(NULL,get(entry,"required"));
    if(apiIs(mapping,"direction","inbound"))each(required,i)push(need,get(paths,str(at(required,i))));
    J data=O("type",txt("object"));
    if(apiIn(apiMedia(format),"application/xml application/fhir+xml"))data=O("type",txt("string"),"contentMediaType",txt(apiMedia(format)));
    if(!strncmp(format,"ins",3))data=insuranceShape(get(get(apiInsuranceModels(),format),"schema"),need);
    else if(apiIn(format,"peppol pain001"))data=apiInvoiceShape(get(apiPaymentModels(),format));
    else if(!has(documents(),format)&&!eq(format,"ngds"))data=apiRecordShape(get(get(apiRecordModels(),format),"model"),need);
    put(data,"title",get(entry,"label"));
    put(data,"x-duavia-profile",txt(format));
    return data;
}
