#include "api.h"

static J direct(const char *keys){
    J names=apiWords(keys),props=obj();
    each(names,i)put(props,str(at(names,i)),at(names,i));
    return props;
}

static void fieldNames(J schema,J names){
    if(apiString(schema)){
        if(str(schema)[0]!='=')push(names,schema);
    }else if(apiArray(schema))fieldNames(at(schema,0),names);
    else{
        apiEachObject(schema,k,v){(void)k;fieldNames(v,names);}
    }
}

static J model(const char *label,const char *standard,J schema,const char *required){
    J names=arr();
    fieldNames(schema,names);
    return O("label",txt(label),"standard",txt(standard),"model",schema,"required",apiWords(required),"fields",names);
}

static J resource(J base,const char *kind,J parts){
    J data=apiMerge(base,parts);
    put(data,"resourceType",txt(fmt("=%s",kind)));
    return model(fmt("HL7 FHIR R4 %s",kind),"fhirjson",data,"");
}

static J reference(const char *prefix,const char *kind){
    return O("href",txt(fmt("%sHref",prefix)),"sourcedId",txt(fmt("%sSourcedId",prefix)),"type",txt(fmt("=%s",kind)));
}

static J roster(const char *kind,const char *name,J props,const char *required){
    const char *common="sourcedId status dateLastModified";
    return model(fmt("OneRoster 1.2 %s",name),"rosterdoc",O(kind,apiMerge(direct(common),props)),fmt("%s %s",common,required));
}

J apiRecordModels(void){
    J base=O("id",txt("id"),"active",txt("active"),"meta",O("versionId",txt("versionId"),"lastUpdated",txt("lastUpdated"),
        "source",txt("metaSource"),"profile",A(txt("profile"))),
        "identifier",A(O("use",txt("identifierUse"),"system",txt("identifierSystem"),"value",txt("identifierValue"))),
        "telecom",A(O("system",txt("telecomSystem"),"value",txt("telecomValue"),"use",txt("telecomUse"))),
        "address",A(apiMerge(direct("city district state postalCode country"),O("use",txt("addressUse"),
            "type",txt("addressType"),"text",txt("addressText"),"line",A(txt("addressLine"))))));
    J person=O("name",A(O("use",txt("nameUse"),"text",txt("nameText"),"family",txt("family"),"given",A(txt("given")),
        "prefix",A(txt("prefix")),"suffix",A(txt("suffix")))),"gender",txt("gender"),"birthDate",txt("birthDate"));
    J patient=apiMerge(person,direct("deceasedBoolean deceasedDateTime multipleBirthBoolean"));
    put(patient,"managingOrganization",O("reference",txt("organizationReference"),"display",txt("organizationDisplay")));
    J org=O("name",txt("name"),"alias",A(txt("alias")),"partOf",O("reference",txt("parentReference"),"display",txt("parentDisplay")));
    J context=txt("=https://ref.gs1.org/standards/epcis/2.0.0/epcis-context.jsonld");
    J event=apiMerge(direct("eventTime eventTimeZoneOffset eventID recordTime action bizStep disposition certificationInfo"),
        O("type",txt("=ObjectEvent"),"epcList",A(txt("epc")),"readPoint",O("id",txt("readPoint")),"bizLocation",O("id",txt("bizLocation"))));
    J doc=apiMerge(direct("creationDate instanceIdentifier sender receiver"),O("@context",context,"type",txt("=EPCISDocument"),
        "schemaVersion",txt("=2.0"),"id",txt("documentId"),"epcisBody",O("eventList",A(event))));
    const char *mandatory="eventTime eventTimeZoneOffset epc action";
    J organization=apiMerge(direct("name type identifier"),O("parent",reference("parent","org"),"children",A(reference("child","org"))));
    J course=apiMerge(direct("title courseCode"),O("org",reference("org","org"),"schoolYear",reference("schoolYear","academicSession"),
        "grades",A(txt("grade")),"subjects",A(txt("subject")),"subjectCodes",A(txt("subjectCode"))));
    J user=direct("userMasterIdentifier username enabledUser givenName familyName middleName preferredFirstName preferredMiddleName preferredLastName pronouns identifier email sms phone");
    put(user,"roles",A(apiMerge(direct("roleType role beginDate endDate userProfile"),O("org",reference("org","org")))));
    put(user,"primaryOrg",reference("primaryOrg","org"));
    put(user,"grades",A(txt("grade")));
    return O("fhirpatient",resource(base,"Patient",patient),"fhirorg",resource(base,"Organization",org),
        "fhirpractitioner",resource(base,"Practitioner",person),"epcis",model("GS1 EPCIS 2.0 EPCISDocument","epcisdoc",doc,fmt("creationDate %s",mandatory)),
        "epcisobject",model("GS1 EPCIS 2.0 ObjectEvent","epcisdoc",apiMerge(event,O("@context",context)),mandatory),
        "rosterorg",roster("org","Org",organization,"name type identifier"),"rostercourse",roster("course","Course",course,"title courseCode"),
        "rosteruser",roster("user","User",user,"enabledUser givenName familyName roleType role orgHref orgSourcedId"));
}
