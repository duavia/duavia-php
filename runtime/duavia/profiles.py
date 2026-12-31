from . import profile_epcis, profile_fhir, profile_iso, profile_ngds, profile_peppol, profile_roster
from .db import Fault
from .shape import require
from . import standard_documents as documents

PROFILES = {
    "ixl": dict(label="Duavia IXL · JSON", media="application/json", fields=(), required=("id",)),
    "ngds": profile_ngds.BASE,
    **dict.fromkeys(profile_ngds.INSURANCE, profile_ngds.BASE),
    **documents.catalog(),
    **profile_fhir.PROFILES, **profile_iso.PROFILES, **profile_epcis.PROFILES,
    **profile_roster.PROFILES, **profile_peppol.PROFILES,
}


def descriptor(fmt):
    if fmt in profile_ngds.INSURANCE:
        return profile_ngds.bundled(fmt)[0]
    return PROFILES[fmt]


def catalog():
    return {key: {k: entry[k] for k in ("label", "media", "fields", "required", "document") if k in entry}
            for key, entry in ((fmt, descriptor(fmt)) for fmt in PROFILES)}


def validate_mapping(mapping):
    fmt, fields = mapping["format"], mapping["fields"]
    require(mapping["root"] == "" and mapping["method"] != "DELETE", "invalid-format")
    if fmt == "ixl":
        require(fields.get("id") == "id" and all("." not in path for path in fields.values()), "invalid-fields")
        return
    profile = profile_ngds.describe(mapping.get("schema")) if fmt == "ngds" else descriptor(fmt)
    paths = set(fields.values())
    require(paths <= set(profile["fields"]), "invalid-fields")
    if mapping["direction"] == "outbound":
        require(set(profile["required"]) <= paths, "invalid-fields")


def check_values(entry, values):
    require(isinstance(values, dict) and set(entry["required"]) <= values.keys()
            and values.keys() <= set(entry["fields"]), "invalid-profile-fields")
    require(all(values[key] is not None for key in entry["required"]), "missing-required")


def read(mapping, raw):
    fmt = mapping["format"]
    if fmt in profile_ngds.FORMATS:
        values = profile_ngds.decode(mapping, raw)
    elif fmt in documents.STANDARDS:
        values = documents.read(mapping, raw)
    else:
        entry = PROFILES[fmt]
        values = entry["decode"](raw)
        check_values(entry, values)
        documents.validate(fmt, raw)
    return {key: values[path] for key, path in mapping["fields"].items() if path in values}


def write(mapping, data):
    try:
        fmt = mapping["format"]
        if fmt in profile_ngds.FORMATS:
            return profile_ngds.encode(mapping, data)
        if fmt in documents.STANDARDS:
            return documents.write(fmt, data)
        entry = PROFILES[fmt]
        values = {k: v for k, v in data.items() if v is not None}
        check_values(entry, values)
        raw = entry["encode"](values)
        documents.validate(fmt, raw)
        return raw
    except (ValueError, KeyError, TypeError, RecursionError, ArithmeticError, AttributeError, IndexError) as exc:
        raise Fault(422, "invalid-profile-document") from exc


def ixl_event(mapping, event, projected):
    from .inbox import document, valid_id
    body = {key: event[key] for key in ("event_id", "root_event_id", "delivery_id", "correlation_id",
                                        "operation", "object_key", "batch_id") if key in event}
    for key in ("event_id", "root_event_id", "delivery_id", "correlation_id"):
        valid_id(body.get(key))
    require(body.get("object_key") == mapping["object_key"] and body.get("operation") == mapping["operation"],
            "event-operation")
    if body["operation"] == "export":
        valid_id(body.get("batch_id"))
    valid_id(projected.get("id"), 160)
    body["data"] = projected
    if "expected" in event:
        paths = mapping["fields"]
        old = document(event["expected"])
        expected = {paths[k]: value for k, value in old.items() if k in paths}
        if expected:
            body["expected"] = expected
    return body


def receive_ixl(inbox, client, mapping, payload, idem, expected):
    from .inbox import document
    require(expected is None, "unexpected-header")
    require(payload.get("object_key") == mapping["object_key"] and payload.get("operation") == mapping["operation"],
            "event-operation")
    reverse = mapping["compiled"]["tree"]
    for attr in ("data", "expected"):
        if attr in payload:
            values = document(payload[attr], reverse.keys())
            payload[attr] = {reverse[path]: value for path, value in values.items()}
    return inbox.receive_event(*client, idem, payload)
