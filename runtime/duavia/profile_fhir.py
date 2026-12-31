import re
from .profile_record import day, instant, profile, uri
from .shape import require

BASE = {
    "id": "id",
    "meta": {"versionId": "versionId", "lastUpdated": "lastUpdated", "source": "metaSource", "profile": ["profile"]},
    "identifier": [{"use": "identifierUse", "system": "identifierSystem", "value": "identifierValue"}],
    "active": "active",
    "telecom": [{"system": "telecomSystem", "value": "telecomValue", "use": "telecomUse"}],
    "address": [{"use": "addressUse", "type": "addressType", "text": "addressText", "line": ["addressLine"],
                 "city": "city", "district": "district", "state": "state", "postalCode": "postalCode", "country": "country"}]
}
PERSON = {
    "name": [{"use": "nameUse", "text": "nameText", "family": "family", "given": ["given"],
              "prefix": ["prefix"], "suffix": ["suffix"]}],
    "gender": "gender",
    "birthDate": "birthDate"
}
PATIENT = {
    **PERSON,
    "deceasedBoolean": "deceasedBoolean",
    "deceasedDateTime": "deceasedDateTime",
    "multipleBirthBoolean": "multipleBirthBoolean",
    "managingOrganization": {"reference": "organizationReference", "display": "organizationDisplay"}
}
ORGANIZATION = {
    "name": "name",
    "alias": ["alias"],
    "partOf": {"reference": "parentReference", "display": "parentDisplay"}
}
CODES = {
    "identifierUse": ("usual", "official", "temp", "secondary", "old"),
    "telecomSystem": ("phone", "fax", "email", "pager", "url", "sms", "other"),
    "telecomUse": ("home", "work", "temp", "old", "mobile"),
    "addressUse": ("home", "work", "temp", "old", "billing"),
    "addressType": ("postal", "physical", "both"),
    "nameUse": ("usual", "official", "temp", "nickname", "anonymous", "old", "maiden"),
    "gender": ("male", "female", "other", "unknown")
}


def partial_date(text):
    require(re.fullmatch(r"[0-9]{4}(?:-[0-9]{2}(?:-[0-9]{2})?)?", text), "profile-date")
    day(text + "-01" * (2 - text.count("-")))


def resource(kind, parts):
    def validate(values, inbound):
        for key in values.keys() & CODES.keys():
            require(values[key] in CODES[key], "profile-code")
        for key in ("id", "versionId"):
            if key in values:
                require(re.fullmatch(r"[A-Za-z0-9.-]{1,64}", values[key]), "profile-id")
        for key in ("identifierSystem", "metaSource"):
            if key in values:
                uri(values[key])
        if "profile" in values:
            canonical, sep, version = values["profile"].partition("|")
            uri(canonical)
            require(not sep or version and "|" not in version and not re.search(r"\s", version), "profile-uri")
        if "lastUpdated" in values:
            instant(values["lastUpdated"])
        for key in ("parentReference", "organizationReference"):
            if key in values:
                reference = values[key]
                if not re.fullmatch(r"(?:#|Organization/)[A-Za-z0-9.-]{1,64}", reference):
                    uri(reference)
        require(not {"identifierUse", "identifierSystem"}.intersection(values)
                or "identifierValue" in values, "profile-required")
        if {"telecomSystem", "telecomValue", "telecomUse"}.intersection(values):
            require({"telecomSystem", "telecomValue"} <= values.keys(), "profile-required")
        if kind == "Organization":
            require("name" in values or "identifierValue" in values, "profile-required")
            require(values.get("telecomUse") != "home" and values.get("addressUse") != "home", "profile-code")
        if "birthDate" in values:
            partial_date(values["birthDate"])
        if "deceasedDateTime" in values:
            require("deceasedBoolean" not in values, "profile-choice")
            text = values["deceasedDateTime"]
            if "T" in text:
                instant(text)
            else:
                partial_date(text)

    schema = {"resourceType": (kind,), **BASE, **parts}
    return profile("HL7 FHIR R4 " + kind, schema, (), validate, media="application/fhir+json",
                   accepts=("application/json",), booleans=("active", "deceasedBoolean", "multipleBirthBoolean"))


PROFILES = {
    "fhirpatient": resource("Patient", PATIENT),
    "fhirorg": resource("Organization", ORGANIZATION),
    "fhirpractitioner": resource("Practitioner", PERSON)
}
