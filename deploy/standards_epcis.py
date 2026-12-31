import argparse
import re
from pathlib import Path
from urllib.request import urlopen
from xml.etree import ElementTree

BASE = "https://ref.gs1.org/standards/epcis/2.0.0/"
DOCUMENTS = {
    "epcglobal-epcis-2_0.xsd": "urn:epcglobal:epcis:xsd:2",
    "epcglobal-epcis-query-2_0.xsd": "urn:epcglobal:epcis-query:xsd:2",
    "epcglobal-epcis-masterdata-2_0.xsd": "urn:epcglobal:epcis-masterdata:xsd:2",
}
SBDH = "http://www.unece.org/cefact/namespaces/StandardBusinessDocumentHeader"
FILES = {
    **DOCUMENTS,
    "epcglobal.xsd": "urn:epcglobal:xsd:1",
    **dict.fromkeys(("StandardBusinessDocumentHeader.xsd", "DocumentIdentification.xsd", "Partner.xsd",
                     "Manifest.xsd", "BusinessScope.xsd", "BasicTypes.xsd"), SBDH),
}
XSD = "{http://www.w3.org/2001/XMLSchema}"


def localize(match):
    name = match[1].removeprefix(BASE)
    if name == "epcglobal-epcis.xsd":
        name = "epcglobal-epcis-2_0.xsd"
    if name not in FILES:
        raise ValueError("Unexpected EPCIS schema dependency")
    return f'schemaLocation="{name}"'


def download(name):
    with urlopen(BASE + name, timeout=60) as response:
        if not response.url.startswith(BASE):
            raise ValueError("Unexpected EPCIS schema location")
        text = response.read(1048577).decode("utf-8-sig")
    if len(text) > 1048576 or "<!DOCTYPE" in text:
        raise ValueError("Invalid EPCIS schema")
    text = re.sub(r"""schemaLocation\s*=\s*['"]([^'"]+)['"]""", localize, text)
    schema = ElementTree.fromstring(text)
    if schema.tag != XSD + "schema" or schema.get("targetNamespace") != FILES[name]:
        raise ValueError(f"Unexpected namespace for {name}")
    for child in schema:
        if child.tag in (XSD + "include", XSD + "import", XSD + "redefine"):
            if child.get("schemaLocation") not in FILES:
                raise ValueError(f"Unresolved dependency in {name}")
    return text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    folder = parser.parse_args().output
    folder.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        (folder / name).write_text(download(name), encoding="utf-8")


if __name__ == "__main__":
    main()
