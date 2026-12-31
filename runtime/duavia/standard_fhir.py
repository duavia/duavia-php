import json
import re
from functools import lru_cache

from jsonschema import Draft6Validator
from jsonschema.exceptions import ValidationError
from lxml import etree
from referencing import Registry

from .db import Fault, ROOT
from .shape import require
from .standard_json import document

FOLDER = ROOT / "standards" / "fhir"
FHIR = "{http://hl7.org/fhir}"
ERROR = "invalid-fhir-resource"


@lru_cache(maxsize=1)
def definitions():
    schema = json.loads((FOLDER / "fhir.schema.json").read_bytes())
    names = {item["$ref"].split("/")[-1] for item in schema["oneOf"]}
    return schema, names


@lru_cache(maxsize=1)
def xml_schema():
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    return etree.XMLSchema(etree.parse(str(FOLDER / "fhir-single.xsd"), parser))


def xml_resource(raw):
    try:
        root = etree.fromstring(raw, etree.XMLParser(no_network=True, resolve_entities=False, load_dtd=False))
        require(not root.getroottree().docinfo.doctype and root.tag.startswith(FHIR)
                and root.tag[len(FHIR):] in definitions()[1], ERROR)
        xml_schema().assertValid(root)
        identifier = root.find(FHIR + "id")
        return identifier.get("value") if identifier is not None else None
    except (etree.XMLSyntaxError, etree.DocumentInvalid) as exc:
        raise Fault(422, ERROR) from exc


def json_resource(raw):
    schema, names = definitions()
    value = document(raw)
    kind = value.get("resourceType")
    require(isinstance(kind, str) and kind in names, ERROR)
    resource = {"definitions": schema["definitions"], "$ref": "#/definitions/" + kind}
    try:
        Draft6Validator(resource, registry=Registry()).validate(value)
    except (ValidationError, re.error) as exc:
        raise Fault(422, ERROR) from exc
    return value.get("id")


STANDARD = {
    "fhirjson": dict(label="HL7 FHIR R4 · JSON", media="application/fhir+json", accepts=("application/json",),
                     validate=json_resource),
    "fhirxml": dict(label="HL7 FHIR R4 · XML", media="application/fhir+xml", accepts=("application/xml",),
                    validate=xml_resource),
}
