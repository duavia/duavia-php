#include "api.h"

static bool booleanKey(const char *k){return apiIn(k,"active deceasedBoolean multipleBirthBoolean");}

static J describe(J schema,J required,bool *needed){
    if(apiString(schema)){
        const char *name=str(schema);
        if(*name=='='){*needed=true;return O("const",txt(name+1));}
        *needed=contains(required,name);
        return O("type",txt(booleanKey(name)?"boolean":"string"),"x-field",schema);
    }
    if(apiArray(schema))return apiArrayOf(describe(at(schema,0),required,needed),1);
    J props=obj(),keys=arr();
    *needed=false;
    apiEachObject(schema,k,v){
        bool exists=false;
        put(props,k,describe(v,required,&exists));
        if(exists){push(keys,txt(k));if(!apiString(v)||str(v)[0]!='=')*needed=true;}
    }
    return apiObject(props,keys);
}

J apiRecordShape(J model,J required){
    bool needed=false;
    return describe(model,required,&needed);
}

static J encodeRecord(J model,J values){
    if(apiString(model))return get(values,str(model));
    if(apiArray(model)){
        J child=encodeRecord(at(model,0),values);
        return child?A(child):NULL;
    }
    J result=obj();
    bool present=false;
    apiEachObject(model,k,part){
        if(apiString(part)&&str(part)[0]=='='){put(result,k,txt(str(part)+1));continue;}
        J value=encodeRecord(part,values);
        if(value){put(result,k,value);present=true;}
    }
    return present?result:NULL;
}

static void decodeRecord(J model,J data,J values){
    if(apiString(model)){
        const char *k=str(model);
        if(*k=='='){
            if(!strncmp(k,"=https://",9)&&apiArray(data)&&len(data)==1)data=at(data,0);
            require(apiString(data)&&eq(k+1,str(data)),"profile-constant");
        }else put(values,k,data);
        return;
    }
    if(apiArray(model)){
        require(apiArray(data)&&len(data)==1,"profile-cardinality");
        decodeRecord(at(model,0),at(data,0),values);
        return;
    }
    require(apiMap(data)&&apiSubset(apiKeys(data),apiKeys(model)),"profile-fields");
    size_t before=len(values);
    apiEachObject(model,k,part){
        if(has(data,k)||(apiString(part)&&str(part)[0]=='='))decodeRecord(part,get(data,k),values);
    }
    require(len(values)>before,"profile-required");
}

static bool uri(const char *s){return apiPattern("^[a-zA-Z][a-zA-Z0-9+.-]*:[^\\s]+$",s);}
static void fhir(const char *format,J values){
    J codes=O("identifierUse",txt("usual official temp secondary old"),"telecomSystem",txt("phone fax email pager url sms other"),
        "telecomUse",txt("home work temp old mobile"),"addressUse",txt("home work temp old billing"),
        "addressType",txt("postal physical both"),"nameUse",txt("usual official temp nickname anonymous old maiden"),
        "gender",txt("male female other unknown"));
    apiEachObject(values,k,v){
        const char *s=str(v);
        if(has(codes,k))require(apiIn(s,val(codes,k)),"profile-code");
        if(apiIn(k,"id versionId"))require(apiPattern("^[A-Za-z0-9.-]{1,64}$",s),"profile-id");
        if(apiIn(k,"identifierSystem metaSource profile"))require(uri(s),"profile-uri");
        if(apiIn(k,"organizationReference parentReference"))require(uri(s)||apiPattern("^(?:#|Organization/)[A-Za-z0-9.-]{1,64}$",s),"profile-uri");
        if(eq(k,"lastUpdated"))require(apiMoment(s,6,NULL),"profile-date");
        if(apiIn(k,"birthDate deceasedDateTime")){
            if(eq(k,"deceasedDateTime")&&apiMoment(s,6,NULL))continue;
            const char *date=len(v)==4?fmt("%s-01-01",s):len(v)==7?fmt("%s-01",s):s;
            require(apiDay(date),"profile-date");
        }
    }
    if(has(values,"identifierUse")||has(values,"identifierSystem"))require(has(values,"identifierValue"),"profile-required");
    if(has(values,"telecomUse")||has(values,"telecomValue")||has(values,"telecomSystem"))
        require(has(values,"telecomValue")&&has(values,"telecomSystem"),"profile-required");
    if(eq(format,"fhirorg")){
        require(has(values,"name")||has(values,"identifierValue"),"profile-required");
        require(!apiIs(values,"telecomUse","home")&&!apiIs(values,"addressUse","home"),"profile-code");
    }
    require(!has(values,"deceasedBoolean")||!has(values,"deceasedDateTime"),"profile-choice");
}

static void roster(J values){
    const char *modified=val(values,"dateLastModified");
    require(apiMoment(modified,6,NULL)&&apiPattern("(?:Z|[+-]00:00)$",modified),"profile-date");
    require(apiIn(val(values,"status"),"active tobedeleted"),"profile-code");
    J refs=apiWords("org parent primaryOrg child schoolYear");
    each(refs,i){
        const char *key=str(at(refs,i));
        J href=get(values,fmt("%sHref",key)),id=get(values,fmt("%sSourcedId",key));
        require((!!href)==(!!id)&&(!href||uri(str(href))),"profile-reference");
    }
    if(has(values,"enabledUser")){
        require(apiIn(val(values,"enabledUser"),"true false")&&apiIn(val(values,"roleType"),"primary secondary"),"profile-code");
        if(has(values,"userProfile"))require(uri(val(values,"userProfile")),"profile-uri");
        const char *a=val(values,"beginDate"),*b=val(values,"endDate");
        require((!*a||apiDay(a))&&(!*b||(apiDay(b)&&strcmp(a,b)<=0)),"profile-date");
    }
}

static void epcis(J values){
    require(apiIn(val(values,"action"),"ADD OBSERVE DELETE"),"profile-code");
    require(apiPattern("^[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00)$",val(values,"eventTimeZoneOffset")),"profile-offset");
    apiEachObject(values,k,v){
        if(apiIn(k,"creationDate eventTime recordTime"))require(apiMoment(str(v),6,NULL),"profile-date");
        if(apiIn(k,"epc eventID documentId readPoint bizLocation certificationInfo"))require(uri(str(v)),"profile-uri");
    }
}

J apiRecordProfile(const char *format,J values,J raw){
    J model=get(apiRecordModels(),format);
    require(model!=NULL,"invalid-format");
    const char *standard=val(model,"standard");
    if(raw){
        apiStandard(standard,raw);
        values=obj();
        decodeRecord(get(model,"model"),apiJSON(str(raw),len(raw)),values);
    }
    J keys=apiKeys(values);
    require(len(keys)&&apiSubset(get(model,"required"),keys)&&apiSubset(keys,get(model,"fields")),"profile-required");
    apiEachObject(values,k,v){
        if(booleanKey(k))require(apiBool(v),"profile-boolean");
        else require(apiString(v)&&apiPattern("\\S",str(v))&&!apiPattern("[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\x{fffe}\\x{ffff}]",str(v)),"profile-field");
        if(eq(standard,"rosterdoc"))require(!strpbrk(str(v),"\t\r\n"),"profile-field");
    }
    if(eq(standard,"fhirjson"))fhir(format,values);
    if(eq(standard,"rosterdoc"))roster(values);
    if(eq(standard,"epcisdoc"))epcis(values);
    if(raw)return values;
    J document=txt(json(encodeRecord(get(model,"model"),values)));
    apiStandard(standard,document);
    return document;
}
