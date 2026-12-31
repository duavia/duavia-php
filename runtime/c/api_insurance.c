#include "api.h"

static J record(J props,const char *required){
    J result=O("type",txt("object"),"properties",props,"additionalProperties",boolean(true));
    if(required&&*required)put(result,"required",apiWords(required));
    return result;
}

static J stringsOf(const char *names,J props){
    J keys=apiWords(names);
    each(keys,i)put(props,str(at(keys,i)),O("type",txt("string")));
    return props;
}

static J choice(const char *options){return O("type",txt("string"),"enum",apiWords(options));}
static J collection(J item,J page){return record(O("data",apiArrayOf(item,0),"pagination",page),NULL);}
static J insurance(const char *label,J model){return O("label",txt(fmt("Duavia · %s · JSON",label)),"schema",model);}

J apiInsuranceModels(void){
    J text=O("type",txt("string")),date=O("type",txt("string"),"format",txt("date"));
    J stamp=O("type",txt("string"),"format",txt("date-time")),amount=O("type",txt("number"));
    J currency=O("type",txt("string"),"default",txt("USD"));
    J address=record(stringsOf("street1 street2 city state postalCode",O("country",O("type",txt("string"),"default",txt("US")))),NULL);
    J contact=record(O("contactType",choice("Phone Email Fax"),"value",text),NULL);
    J person=stringsOf("organizationName firstName lastName taxId",O("partyType",choice("Insured Claimant Agent Broker Carrier"),
        "address",address,"contacts",apiArrayOf(contact,0)));
    J party=record(apiMerge(person,O("partyId",text)),NULL),partyRequest=record(person,"partyType");
    J benefit=O("coverageType",text,"limit",amount,"deductible",amount,"premium",amount);
    J coverage=record(apiMerge(benefit,O("coverageId",text,"currency",text)),NULL);
    J coverageRequest=record(apiMerge(benefit,O("currency",currency)),"coverageType limit");
    J state=choice("Active Lapsed Cancelled Pending Expired");
    J terms=O("lineOfBusiness",choice("PropertyCasualty Life Annuity Reinsurance"),"effectiveDate",date,"expirationDate",date,
        "premiumAmount",amount,"currency",currency);
    J policy=record(apiMerge(terms,O("policyId",text,"policyNumber",text,"status",state,"insuredParty",party,
        "coverages",apiArrayOf(coverage,0),"createdAt",stamp,"updatedAt",stamp)),NULL);
    J request=record(apiMerge(terms,O("insuredParty",partyRequest,"coverages",apiArrayOf(coverageRequest,0))),
        "lineOfBusiness effectiveDate expirationDate insuredParty");
    J endorsement=record(O("endorsementNumber",text,"effectiveDate",date,"description",text),NULL);
    J change=record(O("status",state,"expirationDate",date,"endorsements",apiArrayOf(endorsement,0),"premiumAmount",amount),NULL);
    J loss=O("policyId",text,"lossDate",date,"lossLocation",address,"lossDescription",text);
    J claim=record(apiMerge(loss,stringsOf("claimId claimNumber policyNumber currency",O("claimant",party,"createdAt",stamp,
        "reportedDate",date,"paidAmount",amount,"reserveAmount",amount,"status",choice("Open Closed Pending Denied Paid")))),NULL);
    J claimRequest=record(apiMerge(loss,O("claimant",partyRequest,"estimatedLossAmount",amount)),"policyId lossDate lossDescription");
    J submission=record(O("applicant",partyRequest,"lineOfBusiness",text,"requestedEffectiveDate",date,
        "requestedExpirationDate",date,"riskDetails",O("type",txt("object"))),"lineOfBusiness applicant requestedEffectiveDate");
    J decision=record(O("submissionId",text,"submittedAt",stamp,"notes",text,"status",choice("Received UnderReview Approved Declined RequiresMoreInfo")),NULL);
    J number=O("type",txt("integer"));
    J page=record(O("page",number,"pageSize",number,"totalPages",number,"totalItems",number),NULL);
    return O("inspolicy",insurance("Policy",policy),"inspolicyreq",insurance("Policy request",request),
        "inspolicyupdate",insurance("Policy update",change),"inspolicylist",insurance("Policy list",collection(policy,page)),
        "inscoverage",insurance("Coverage",coverage),"inscoveragereq",insurance("Coverage request",coverageRequest),
        "insclaim",insurance("Claim",claim),"insclaimrequest",insurance("Claim request",claimRequest),
        "insclaimlist",insurance("Claim list",collection(claim,page)),"insparty",insurance("Party",party),
        "inspartyrequest",insurance("Party request",partyRequest),"inspartylist",insurance("Party list",collection(party,page)),
        "inscontact",insurance("Contact",contact),"insaddress",insurance("Address",address),
        "insunderwriting",insurance("Underwriting submission",submission),"insunderreply",insurance("Underwriting response",decision),
        "inspagination",insurance("Pagination",page),"inserror",insurance("Error",record(O("code",text,"message",text,"details",apiArrayOf(text,0)),NULL)));
}
