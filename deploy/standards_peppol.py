import re
import sys
from hashlib import md5
from io import BytesIO
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

from saxonche import PySaxonProcessor

UBL = "https://docs.oasis-open.org/ubl/os-UBL-2.1/UBL-2.1.zip"
PEPPOL = "https://raw.githubusercontent.com/OpenPEPPOL/peppol-bis-invoice-3/3.0.22/rules/sch/"
SCHXSLT = "https://repo.maven.apache.org/maven2/name/dmaus/schxslt/schxslt2/1.10.3/schxslt2-1.10.3.jar"
RULES = {
    "CEN-EN16931-UBL.sch": "c3cc61e8d32dd16c2a354dc0a10bc033",
    "PEPPOL-EN16931-UBL.sch": "712cc641b2dc464cb1a0f4d877b0d8d5",
}


def fetch(url, digest):
    with urlopen(url, timeout=120) as response:
        content = response.read(64 * 1024 * 1024)
    if md5(content, usedforsecurity=False).hexdigest() != digest:
        raise ValueError(f"Unexpected asset content from {url}")
    return content


def install(directory):
    files = {name: fetch(PEPPOL + name, check) for name, check in RULES.items()}
    with ZipFile(BytesIO(fetch(SCHXSLT, "ba392027ccf2f5fe4356c032885152e1"))) as archive:
        files["transpile.xsl"] = archive.read("content/transpile.xsl")
    with PySaxonProcessor(license=False) as processor:
        processor.set_configuration_property("http://saxon.sf.net/feature/allowedProtocols", "#none")
        processor.set_configuration_property("http://saxon.sf.net/feature/allow-external-functions", "false")
        compiler = processor.new_xslt30_processor()
        transpiler = compiler.compile_stylesheet(stylesheet_text=files["transpile.xsl"].decode("utf-8-sig"))
        for name in RULES:
            rules = processor.parse_xml(xml_text=files[name].decode("utf-8-sig"))
            stylesheet = transpiler.transform_to_string(xdm_node=rules)
            compiler.compile_stylesheet(stylesheet_text=stylesheet)
            files[name.replace(".sch", ".xsl")] = stylesheet.encode("utf-8")
    with ZipFile(BytesIO(fetch(UBL, "d6122e53220eb8e2732ef0d0c7474b21"))) as archive:
        for document in ("Invoice", "CreditNote"):
            name = f"xsd/maindoc/UBL-{document}-2.1.xsd"
            files[name] = archive.read(name)
        for name in archive.namelist():
            if re.fullmatch(r"xsd/common/[a-zA-Z0-9._-]+[.]xsd", name):
                files[name] = archive.read(name)
    for name, content in files.items():
        target = directory / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)


if __name__ == "__main__":
    install(Path(sys.argv[1]))
