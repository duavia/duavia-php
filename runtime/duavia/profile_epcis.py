import re
from .profile_record import OFFSET, instant, profile, uri
from .shape import require

CONTEXT = "https://ref.gs1.org/standards/epcis/2.0.0/epcis-context.jsonld"
LD = (CONTEXT, [CONTEXT])
EVENT = {
    "type": ("ObjectEvent",),
    "eventTime": "eventTime",
    "eventTimeZoneOffset": "eventTimeZoneOffset",
    "eventID": "eventID",
    "recordTime": "recordTime",
    "epcList": ["epc"],
    "action": "action",
    "bizStep": "bizStep",
    "disposition": "disposition",
    "readPoint": {"id": "readPoint"},
    "bizLocation": {"id": "bizLocation"},
    "certificationInfo": "certificationInfo"
}
DOCUMENT = {
    "@context": LD,
    "type": ("EPCISDocument",),
    "schemaVersion": ("2.0",),
    "creationDate": "creationDate",
    "id": "documentId",
    "instanceIdentifier": "instanceIdentifier",
    "sender": "sender",
    "receiver": "receiver",
    "epcisBody": {"eventList": [EVENT]}
}
MANDATORY = ("eventTime", "eventTimeZoneOffset", "epc", "action")
STEPS = frozenset("""
    accepting arriving assembling collecting commissioning consigning creating_class_instance cycle_counting
    decommissioning departing destroying disassembling dispensing encoding entering_exiting holding inspecting
    installing killing loading other packing picking receiving removing repackaging repairing replacing reserving
    retail_selling shipping staging_outbound stock_taking stocking storing transporting unloading unpacking
    void_shipping sensor_reporting sampling
""".split())
DISPOSITIONS = frozenset("""
    active container_closed damaged destroyed dispensed disposed encoded expired in_progress in_transit inactive
    no_pedigree_match non_sellable_other partially_dispensed recalled reserved retail_sold returned sellable_accessible
    sellable_not_accessible stolen unknown available completeness_verified completeness_inferred conformant
    container_open mismatch_instance mismatch_class mismatch_quantity needs_replacement non_conformant unavailable
""".split())


def validate(values, inbound):
    require(values["action"] in ("OBSERVE", "ADD", "DELETE"), "profile-code")
    require(re.fullmatch(OFFSET, values["eventTimeZoneOffset"]), "profile-offset")
    for key in ("creationDate", "eventTime", "recordTime"):
        if key in values:
            instant(values[key])
    for key in ("epc", "eventID", "documentId", "readPoint", "bizLocation", "certificationInfo"):
        if key in values:
            uri(values[key])
    for key, vocabulary in (("bizStep", STEPS), ("disposition", DISPOSITIONS)):
        if key in values and values[key] not in vocabulary:
            value = values[key]
            require(not value.startswith(("urn:epcglobal:cbv", "https://ns.gs1.org/cbv/", "http://ns.gs1.org/cbv/")),
                    "profile-code")
            uri(value)


PROFILES = {
    "epcis": profile("GS1 EPCIS 2.0 EPCISDocument", DOCUMENT, ("creationDate", *MANDATORY), validate,
                     media="application/ld+json", accepts=("application/json",)),
    "epcisobject": profile("GS1 EPCIS 2.0 ObjectEvent", {"@context": LD, **EVENT}, MANDATORY, validate,
                           media="application/ld+json", accepts=("application/json",))
}
