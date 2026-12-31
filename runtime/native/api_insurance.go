package main

import (
	"maps"
	"strings"
)

var apiInsuranceNames = map[string]string{
	"inspolicy": "Policy", "inspolicyreq": "Policy request", "inspolicyupdate": "Policy update", "inspolicylist": "Policy list",
	"inscoverage": "Coverage", "inscoveragereq": "Coverage request", "insclaim": "Claim", "insclaimrequest": "Claim request",
	"insclaimlist": "Claim list", "insparty": "Party", "inspartyrequest": "Party request", "inspartylist": "Party list",
	"inscontact": "Contact", "insaddress": "Address", "insunderwriting": "Underwriting submission",
	"insunderreply": "Underwriting response", "inspagination": "Pagination", "inserror": "Error",
}

var apiInsurance = func() map[string]M {
	text := M{"type": "string"}
	date := M{"type": "string", "format": "date"}
	timestamp := M{"type": "string", "format": "date-time"}
	amount := M{"type": "number"}
	currency := M{"type": "string", "default": "USD"}
	choice := func(options string) M { return M{"type": "string", "enum": strings.Fields(options)} }
	stringsOf := func(keys string, extra M) M {
		fields := maps.Clone(extra)
		for _, k := range strings.Fields(keys) {
			fields[k] = text
		}
		return fields
	}
	record := func(base, extra M, required string) M {
		props := maps.Clone(base)
		maps.Copy(props, extra)
		model := apiObject(props, strings.Fields(required)...)
		model["additionalProperties"] = true
		return model
	}
	address := record(stringsOf("street1 street2 city state postalCode", M{"country": M{"type": "string", "default": "US"}}), nil, "")
	contact := record(M{"contactType": choice("Phone Email Fax"), "value": text}, nil, "")
	person := stringsOf("organizationName firstName lastName taxId", M{
		"partyType": choice("Insured Claimant Agent Broker Carrier"), "address": address, "contacts": apiArray(contact, 0),
	})
	party := record(person, M{"partyId": text}, "")
	partyRequest := record(person, nil, "partyType")
	benefit := M{"coverageType": text, "limit": amount, "deductible": amount, "premium": amount}
	coverage := record(benefit, M{"coverageId": text, "currency": text}, "")
	coverageRequest := record(benefit, M{"currency": currency}, "coverageType limit")
	state := choice("Active Lapsed Cancelled Pending Expired")
	terms := M{"lineOfBusiness": choice("PropertyCasualty Life Annuity Reinsurance"), "effectiveDate": date, "expirationDate": date,
		"premiumAmount": amount, "currency": currency}
	policy := record(terms, M{"policyId": text, "policyNumber": text, "status": state, "insuredParty": party,
		"coverages": apiArray(coverage, 0), "createdAt": timestamp, "updatedAt": timestamp}, "")
	policyRequest := record(terms, M{"insuredParty": partyRequest, "coverages": apiArray(coverageRequest, 0)},
		"lineOfBusiness effectiveDate expirationDate insuredParty")
	endorsement := record(M{"endorsementNumber": text, "effectiveDate": date, "description": text}, nil, "")
	policyUpdate := record(M{"status": state, "expirationDate": date, "endorsements": apiArray(endorsement, 0), "premiumAmount": amount}, nil, "")
	loss := M{"policyId": text, "lossDate": date, "lossLocation": address, "lossDescription": text}
	claim := record(loss, stringsOf("claimId claimNumber policyNumber currency", M{
		"claimant": party, "createdAt": timestamp, "reportedDate": date, "paidAmount": amount,
		"reserveAmount": amount, "status": choice("Open Closed Pending Denied Paid"),
	}), "")
	claimRequest := record(loss, M{"claimant": partyRequest, "estimatedLossAmount": amount}, "policyId lossDate lossDescription")
	submission := record(M{"applicant": partyRequest, "lineOfBusiness": text, "requestedEffectiveDate": date,
		"requestedExpirationDate": date, "riskDetails": M{"type": "object"}}, nil, "lineOfBusiness applicant requestedEffectiveDate")
	decision := record(M{"submissionId": text, "submittedAt": timestamp, "notes": text,
		"status": choice("Received UnderReview Approved Declined RequiresMoreInfo")}, nil, "")
	pages := M{}
	for _, k := range strings.Fields("page pageSize totalPages totalItems") {
		pages[k] = M{"type": "integer"}
	}
	pagination := record(pages, nil, "")
	collection := func(item M) M { return record(M{"data": apiArray(item, 0), "pagination": pagination}, nil, "") }
	return map[string]M{
		"inspolicy": policy, "inspolicyreq": policyRequest, "inspolicyupdate": policyUpdate, "inspolicylist": collection(policy),
		"inscoverage": coverage, "inscoveragereq": coverageRequest, "insclaim": claim, "insclaimrequest": claimRequest,
		"insclaimlist": collection(claim), "insparty": party, "inspartyrequest": partyRequest, "inspartylist": collection(party),
		"inscontact": contact, "insaddress": address, "insunderwriting": submission, "insunderreply": decision,
		"inspagination": pagination, "inserror": record(M{"code": text, "message": text, "details": apiArray(text, 0)}, nil, ""),
	}
}()
