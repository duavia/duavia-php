import json
from functools import lru_cache
from pathlib import Path
from zipfile import ZipFile

from lxml import etree

BUNDLE = Path(__file__).parent / "standards" / "iso" / "schemas.zip"


def parse(data: bytes):
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, recover=False,
                             huge_tree=False, collect_ids=False)
    root = etree.fromstring(data, parser)
    info = root.getroottree().docinfo
    if info.doctype or info.encoding.upper().replace("-", "") != "UTF8":
        raise ValueError("Invalid ISO 20022 encoding or document type")
    return root


@lru_cache(maxsize=1)
def catalogue():
    with ZipFile(BUNDLE) as archive:
        return json.loads(archive.read("catalogue.json"))["namespaces"]


@lru_cache(maxsize=24)
def validator(name: str):
    with ZipFile(BUNDLE) as archive:
        return etree.XMLSchema(parse(archive.read(name)))


def validate(raw: bytes) -> str | None:
    try:
        root = parse(raw)
        namespace = etree.QName(root).namespace
        name = catalogue().get(namespace)
        if not name or not validator(name).validate(root):
            raise ValueError("Invalid ISO 20022 message")
    except etree.LxmlError:
        raise ValueError("Invalid ISO 20022 XML") from None
    names = {"iso": namespace}
    if etree.QName(root).localname == "AppHdr":
        return root.findtext("iso:BizMsgIdr", namespaces=names)
    return root.findtext("./*/iso:GrpHdr/iso:MsgId", namespaces=names)


STANDARD = {"isodoc": dict(label="ISO 20022", media="application/xml", validate=validate)}
