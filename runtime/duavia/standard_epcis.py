from functools import lru_cache

from lxml import etree

from .db import ROOT, Fault
from .shape import require
from .standard_iso import parse

FOLDER = ROOT / "standards" / "epcis"
SCHEMAS = {
    "{urn:epcglobal:epcis:xsd:2}EPCISDocument": "epcglobal-epcis-2_0.xsd",
    "{urn:epcglobal:epcis-query:xsd:2}EPCISQueryDocument": "epcglobal-epcis-query-2_0.xsd",
    "{urn:epcglobal:epcis-masterdata:xsd:2}EPCISMasterDataDocument": "epcglobal-epcis-masterdata-2_0.xsd",
}
HEADER = {"h": "http://www.unece.org/cefact/namespaces/StandardBusinessDocumentHeader"}
ERROR = "invalid-epcis-document"


@lru_cache(maxsize=3)
def schema(name):
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    try:
        return etree.XMLSchema(etree.parse(str(FOLDER / name), parser))
    except (OSError, etree.LxmlError) as error:
        raise Fault(503, "schema-unavailable") from error


def validate(raw):
    try:
        root = parse(raw)
        name = SCHEMAS.get(root.tag)
        require(name and schema(name).validate(root), ERROR)
        return root.findtext("EPCISHeader/h:StandardBusinessDocumentHeader/h:DocumentIdentification/h:InstanceIdentifier",
                             namespaces=HEADER)
    except (ValueError, etree.LxmlError) as error:
        raise Fault(422, ERROR) from error


STANDARD = {
    "epcisxml": dict(label="GS1 EPCIS 2.0 · XML", media="application/xml", validate=validate)
}
