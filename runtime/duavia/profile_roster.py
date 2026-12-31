import re
from .profile_record import day, instant, profile, uri
from .shape import require

ORG_TYPES = {"department", "district", "local", "national", "school", "state"}
ROLES = {"aide", "counselor", "districtAdministrator", "guardian", "parent", "principal", "proctor", "relative",
         "siteAdministrator", "student", "systemAdministrator", "teacher"}
COMMON = {"sourcedId": "sourcedId", "status": "status", "dateLastModified": "dateLastModified"}


def reference(prefix, kind="org"):
    return {"href": prefix + "Href", "sourcedId": prefix + "SourcedId", "type": (kind,)}


ORG = {
    "name": "name",
    "type": "type",
    "identifier": "identifier",
    "parent": reference("parent"),
    "children": [reference("child")]
}
COURSE = {
    "title": "title",
    "courseCode": "courseCode",
    "org": reference("org"),
    "schoolYear": reference("schoolYear", "academicSession"),
    "grades": ["grade"],
    "subjects": ["subject"],
    "subjectCodes": ["subjectCode"]
}
USER = {
    "userMasterIdentifier": "userMasterIdentifier",
    "username": "username",
    "enabledUser": "enabledUser",
    "givenName": "givenName",
    "familyName": "familyName",
    "middleName": "middleName",
    "preferredFirstName": "preferredFirstName",
    "preferredMiddleName": "preferredMiddleName",
    "preferredLastName": "preferredLastName",
    "pronouns": "pronouns",
    "roles": [{"roleType": "roleType", "role": "role", "org": reference("org"),
               "beginDate": "beginDate", "endDate": "endDate", "userProfile": "userProfile"}],
    "primaryOrg": reference("primaryOrg"),
    "identifier": "identifier",
    "email": "email",
    "sms": "sms",
    "phone": "phone",
    "grades": ["grade"]
}


def validate(values, inbound):
    require(all(not re.search(r"[\n\r\t]", v) for v in values.values()), "profile-field")
    require(not instant(values["dateLastModified"]).utcoffset(), "profile-date")
    require(values["status"] in ("active", "tobedeleted"), "profile-code")
    for field, codes in (("role", ROLES), ("type", ORG_TYPES)):
        if field in values:
            require(values[field] in codes or re.fullmatch(r"ext:[A-Za-z0-9._-]+", values[field]), "profile-code")
    for prefix in ("org", "primaryOrg", "parent", "child", "schoolYear"):
        ref, href = prefix + "SourcedId", prefix + "Href"
        require((ref in values) == (href in values), "profile-reference")
        if href in values:
            uri(values[href])
    if "enabledUser" in values:
        require(values["enabledUser"] in ("true", "false"), "profile-boolean")
        require(values["roleType"] in ("primary", "secondary"), "profile-code")
        if "userProfile" in values:
            uri(values["userProfile"])
        start = day(values["beginDate"]) if "beginDate" in values else None
        end = day(values["endDate"]) if "endDate" in values else None
        require(not start or not end or start <= end, "profile-date")


def entry(kind, fields, required):
    return profile("OneRoster 1.2 " + kind.capitalize(), {kind: {**COMMON, **fields}}, (*COMMON, *required), validate)


PROFILES = {
    "rosterorg": entry("org", ORG, ("name", "type", "identifier")),
    "rostercourse": entry("course", COURSE, ("title", "courseCode")),
    "rosteruser": entry("user", USER, ("enabledUser", "givenName", "familyName", "roleType", "role", "orgHref",
                                      "orgSourcedId"))
}
