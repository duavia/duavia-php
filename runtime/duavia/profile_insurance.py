from .contract_shapes import array, obj

TEXT = {"type": "string"}
AMOUNT = {"type": "number"}
DATE = dict(TEXT, format="date")
TIME = dict(TEXT, format="date-time")
MONEY = dict(TEXT, default="USD")


def record(*required, **properties):
    return dict(obj(properties, *required), additionalProperties=True)


def choice(*values):
    return dict(TEXT, enum=list(values))


ADDRESS = record(street1=TEXT, street2=TEXT, city=TEXT, state=TEXT, postalCode=TEXT, country=dict(TEXT, default="US"))
CONTACT = record(contactType=choice("Phone", "Email", "Fax"), value=TEXT)
PERSON = dict(partyType=choice("Insured", "Claimant", "Agent", "Broker", "Carrier"),
              organizationName=TEXT, firstName=TEXT, lastName=TEXT, taxId=TEXT, address=ADDRESS, contacts=array(CONTACT))
PARTY = record(partyId=TEXT, **PERSON)
PARTY_REQUEST = record("partyType", **PERSON)
BENEFIT = dict(coverageType=TEXT, limit=AMOUNT, deductible=AMOUNT, premium=AMOUNT)
COVERAGE = record(coverageId=TEXT, currency=TEXT, **BENEFIT)
COVERAGE_REQUEST = record("coverageType", "limit", currency=MONEY, **BENEFIT)

POLICY_STATE = choice("Active", "Lapsed", "Cancelled", "Pending", "Expired")
TERMS = dict(lineOfBusiness=choice("PropertyCasualty", "Life", "Annuity", "Reinsurance"),
             effectiveDate=DATE, expirationDate=DATE, premiumAmount=AMOUNT, currency=MONEY)
POLICY = record(**TERMS, policyId=TEXT, policyNumber=TEXT, status=POLICY_STATE, insuredParty=PARTY,
                coverages=array(COVERAGE), createdAt=TIME, updatedAt=TIME)
POLICY_REQUEST = record("lineOfBusiness", "effectiveDate", "expirationDate", "insuredParty",
                        **TERMS, insuredParty=PARTY_REQUEST, coverages=array(COVERAGE_REQUEST))
ENDORSEMENT = record(endorsementNumber=TEXT, effectiveDate=DATE, description=TEXT)
POLICY_UPDATE = record(status=POLICY_STATE, expirationDate=DATE, endorsements=array(ENDORSEMENT), premiumAmount=AMOUNT)

LOSS = dict(policyId=TEXT, lossDate=DATE, lossLocation=ADDRESS, lossDescription=TEXT)
CLAIM = record(**LOSS, claimId=TEXT, claimNumber=TEXT, policyNumber=TEXT, claimant=PARTY, createdAt=TIME,
               reportedDate=DATE, paidAmount=AMOUNT, reserveAmount=AMOUNT, currency=TEXT,
               status=choice("Open", "Closed", "Pending", "Denied", "Paid"))
CLAIM_REQUEST = record("policyId", "lossDate", "lossDescription", **LOSS,
                       claimant=PARTY_REQUEST, estimatedLossAmount=AMOUNT)
SUBMISSION = record("lineOfBusiness", "applicant", "requestedEffectiveDate", applicant=PARTY_REQUEST,
                    lineOfBusiness=TEXT, requestedEffectiveDate=DATE, requestedExpirationDate=DATE,
                    riskDetails={"type": "object"})
DECISION = record(submissionId=TEXT, submittedAt=TIME, notes=TEXT,
                  status=choice("Received", "UnderReview", "Approved", "Declined", "RequiresMoreInfo"))
PAGINATION = record(**dict.fromkeys(("page", "pageSize", "totalPages", "totalItems"), {"type": "integer"}))


def collection(item):
    return record(data=array(item), pagination=PAGINATION)


INSURANCE = {
    "inspolicy": ("Policy", POLICY),
    "inspolicyreq": ("Policy request", POLICY_REQUEST),
    "inspolicyupdate": ("Policy update", POLICY_UPDATE),
    "inspolicylist": ("Policy list", collection(POLICY)),
    "inscoverage": ("Coverage", COVERAGE),
    "inscoveragereq": ("Coverage request", COVERAGE_REQUEST),
    "insclaim": ("Claim", CLAIM),
    "insclaimrequest": ("Claim request", CLAIM_REQUEST),
    "insclaimlist": ("Claim list", collection(CLAIM)),
    "insparty": ("Party", PARTY),
    "inspartyrequest": ("Party request", PARTY_REQUEST),
    "inspartylist": ("Party list", collection(PARTY)),
    "inscontact": ("Contact", CONTACT),
    "insaddress": ("Address", ADDRESS),
    "insunderwriting": ("Underwriting submission", SUBMISSION),
    "insunderreply": ("Underwriting response", DECISION),
    "inspagination": ("Pagination", PAGINATION),
    "inserror": ("Error", record(code=TEXT, message=TEXT, details=array(TEXT))),
}
