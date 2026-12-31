from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache, partial
from pathlib import Path

from lxml import etree

from .db import Fault
from .profile_peppol import NAMESPACES
from .shape import require

ASSETS = Path(__file__).parent / "standards" / "peppol"
SVRL = "{http://purl.oclc.org/dsdl/svrl}"
WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="duavia-peppol")


def parser():
    return etree.XMLParser(load_dtd=False, resolve_entities=False, no_network=True)


def source(name):
    return (ASSETS / name).read_text(encoding="utf-8-sig")


@lru_cache(maxsize=2)
def schema(kind):
    path = ASSETS / "xsd" / "maindoc" / f"UBL-{kind}-2.1.xsd"
    try:
        return etree.XMLSchema(etree.parse(str(path), parser()))
    except (OSError, etree.LxmlError):
        raise Fault(503, "peppol-validator-unavailable") from None


@lru_cache(maxsize=1)
def rules():
    from saxonche import PySaxonApiError, PySaxonProcessor

    try:
        processor = PySaxonProcessor(license=False)
        processor.set_configuration_property("http://saxon.sf.net/feature/allowedProtocols", "#none")
        processor.set_configuration_property("http://saxon.sf.net/feature/allow-external-functions", "false")
        compiler = processor.new_xslt30_processor()
        validators = [compiler.compile_stylesheet(stylesheet_text=source(f"{prefix}-EN16931-UBL.xsl"))
                      for prefix in ("CEN", "PEPPOL")]
        return processor, validators
    except (OSError, PySaxonApiError, ValueError, TypeError):
        raise Fault(503, "peppol-validator-unavailable") from None


def check_report(report):
    if report.tag != SVRL + "schematron-output" or report.find(".//" + SVRL + "fired-rule") is None:
        raise Fault(503, "peppol-validator-unavailable")
    require(report.find(".//" + SVRL + "error") is None, "peppol-rule-error")
    for issue in report.iter(SVRL + "failed-assert", SVRL + "successful-report"):
        require(issue.get("flag") in ("warning", "information", "info"), "peppol-rule-violation")


def validate(raw, kind):
    from saxonche import PySaxonApiError

    text = raw.decode("utf-8-sig")
    try:
        root = etree.fromstring(raw, parser())
    except etree.XMLSyntaxError:
        raise ValueError("invalid-peppol-xml") from None
    info = root.getroottree().docinfo
    require(not info.doctype and info.encoding.upper() == "UTF-8", "invalid-peppol-xml")
    require(root.tag == f"{{urn:oasis:names:specification:ubl:schema:xsd:{kind}-2}}{kind}", "peppol-document")
    require(schema(kind).validate(root), "peppol-schema")
    identifier = "".join(root.find("{" + NAMESPACES["cbc"] + "}ID").itertext())
    require(identifier.strip(), "missing-document-id")
    processor, validators = rules()
    try:
        document = processor.parse_xml(xml_text=text)
        for validator in validators:
            result = validator.transform_to_string(xdm_node=document)
            check_report(etree.fromstring(result.encode("utf-8"), parser()))
    except (PySaxonApiError, etree.XMLSyntaxError):
        raise ValueError("invalid-peppol-document") from None
    return identifier


def submit(raw, kind):
    return WORKER.submit(validate, raw, kind).result()


STANDARD = {
    key: dict(label="Peppol BIS Billing 3 · UBL " + kind, media="application/xml", validate=partial(submit, kind=kind))
    for key, kind in (("peppoldoc", "Invoice"), ("peppolcredit", "CreditNote"))
}
