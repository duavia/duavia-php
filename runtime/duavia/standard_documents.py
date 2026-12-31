import re

from . import profile_epcis, profile_fhir, profile_roster
from . import standard_epcis, standard_fhir, standard_iso, standard_json, standard_peppol
from .shape import require

STANDARDS = {
    **standard_fhir.STANDARD, **standard_iso.STANDARD, **standard_json.STANDARD, **standard_epcis.STANDARD,
    **standard_peppol.STANDARD,
}
VALIDATORS = {
    **dict.fromkeys(profile_fhir.PROFILES, "fhirjson"),
    **dict.fromkeys(profile_roster.PROFILES, "rosterdoc"),
    **dict.fromkeys(profile_epcis.PROFILES, "epcisdoc"),
    "pain001": "isodoc", "peppol": "peppoldoc",
}


def validate(fmt, raw):
    require(len(raw) <= 1048576, "profile-size")
    entry = STANDARDS[VALIDATORS.get(fmt, fmt)]
    if entry["media"].endswith("xml"):
        match = re.match(rb"""(?:\xef\xbb\xbf)?<\?xml\s+[^?]*encoding\s*=\s*["']([^"']+)""", raw, re.I)
        require(not match or match[1].lower() == b"utf-8", "profile-encoding")
    return entry["validate"](raw)


def catalog():
    return {key: dict(spec, document=True, fields=("document", "documentId"), required=("document",))
            for key, spec in STANDARDS.items()}


def check_mapping(mapping, definition):
    if mapping["format"] not in STANDARDS:
        return
    fields = mapping["fields"]
    inbound = mapping["direction"] == "inbound"
    if "id" in fields:
        require(inbound and fields["id"] == "documentId", "invalid-fields")
    if inbound and mapping["operation"] == "delete":
        return
    columns = {f["key"] for f in definition["fields"] if f["type"] == "string" and not f.get("mapping")}
    document = set(fields) - {"id"}
    require(len(document) == 1 and document <= columns and fields[next(iter(document))] == "document",
            "invalid-fields")


def read(mapping, raw):
    text = raw.decode("utf-8")
    identifier = validate(mapping["format"], raw)
    if "id" in mapping["fields"]:
        require(isinstance(identifier, str) and identifier, "missing-document-id")
    return {"document": text, "documentId": identifier}


def write(fmt, data):
    require(isinstance(data.get("document"), str), "missing-document")
    raw = data["document"].encode("utf-8")
    validate(fmt, raw)
    return raw
