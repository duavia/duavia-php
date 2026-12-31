import json
from decimal import Decimal
from functools import lru_cache

from jsonschema import Draft7Validator, Draft202012Validator, FormatChecker
from referencing import Registry

from .db import ROOT, Fault
from .shape import require

DIRECTORY = ROOT / "standards"
CHECKER = FormatChecker()


def reject_constant(_):
    raise ValueError("invalid-json-number")


def document(raw):
    from .formats import unique
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_float=Decimal, parse_constant=reject_constant)
    require(isinstance(value, dict) and value, "profile-fields")
    return value


def load(filename):
    try:
        return json.loads((DIRECTORY / filename).read_bytes())
    except (OSError, ValueError) as error:
        raise Fault(503, "schema-unavailable") from error


@lru_cache(maxsize=1)
def epcis_schema():
    return Draft7Validator(load("epcis-2.0.json"), format_checker=CHECKER, registry=Registry())


def epcis(raw):
    value = document(raw)
    require(epcis_schema().is_valid(value), "invalid-epcis-document")
    if value["type"] in ("EPCISDocument", "EPCISQueryDocument"):
        return value.get("id")
    return value.get("eventID")


@lru_cache(maxsize=1)
def roster_schemas():
    index = {}
    for service in ("rostering", "gradebook", "resource"):
        bundle = load(f"oneroster-{service}.json")
        definitions = bundle["definitions"]
        for descriptor in bundle["anyOf"]:
            kind = descriptor["$ref"].removeprefix("#/definitions/")
            schema = {**descriptor, "definitions": definitions}
            check = Draft202012Validator(schema, format_checker=CHECKER, registry=Registry())
            for key in definitions[kind]["properties"]:
                index.setdefault(key, []).append(check)
    return index


def roster(raw):
    value = document(raw)
    candidates = roster_schemas().get(next(iter(value)), ())
    require(any(schema.is_valid(value) for schema in candidates), "invalid-oneroster-document")
    if len(value) == 1:
        item = next(iter(value.values()))
        if isinstance(item, dict):
            return item.get("sourcedId")
    return None


STANDARD = {
    "epcisdoc": dict(label="GS1 EPCIS 2.0 · JSON-LD", media="application/ld+json", accepts=("application/json",),
                     validate=epcis),
    "rosterdoc": dict(label="OneRoster 1.2 · REST/JSON", media="application/json", validate=roster)
}
