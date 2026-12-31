import json
import re
import sys
from io import BytesIO
from pathlib import Path
from urllib.request import urlopen
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

REVISION = "840843417e5746c1f5b15f023044870bc3e650a8"
SOURCE = f"https://codeload.github.com/tatenadev/iso20022/zip/{REVISION}"
ROOT = f"iso20022-{REVISION}/"
MESSAGE = re.compile(r"[a-z]{4}\.[0-9]{3}\.[0-9]{3}\.[0-9]{2}\.xsd")
XS = "{http://www.w3.org/2001/XMLSchema}"


def package(target: Path):
    with urlopen(SOURCE, timeout=120) as response:
        source = BytesIO(response.read())
    output = BytesIO()
    namespaces = {}
    with ZipFile(source) as files, ZipFile(output, "w") as archive:
        def add(name, content):
            archive.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED)

        add("LICENSE", files.read(ROOT + "LICENSE"))
        for path in sorted(files.namelist()):
            if not path.startswith(ROOT + "xsd/") or not path.endswith(".xsd"):
                continue
            name = path.removeprefix(ROOT + "xsd/")
            if not MESSAGE.fullmatch(name):
                raise ValueError(f"Unexpected ISO 20022 schema file: {path}")
            data = files.read(path)
            schema = ElementTree.fromstring(data)
            if schema.tag != XS + "schema" or any(schema.find(XS + tag) is not None
                                                   for tag in ("include", "import", "redefine")):
                raise ValueError(f"Expected a self-contained XSD: {name}")
            namespace = schema.attrib["targetNamespace"]
            if name != namespace.rsplit(":", 1)[-1] + ".xsd":
                if name == "acmt.001.001.01.xsd" and namespace.endswith(":acmt.001.001.02"):
                    continue
                raise ValueError(f"Schema name and namespace disagree: {name}")
            namespaces[namespace] = name
            add(name, data)
        if len(namespaces) != 3248 or "pain.001.001.09.xsd" not in namespaces.values():
            raise ValueError("Incomplete ISO 20022 catalogue")
        add("catalogue.json", json.dumps({"source": SOURCE, "namespaces": namespaces}, sort_keys=True))
    target.mkdir(parents=True, exist_ok=True)
    (target / "schemas.zip").write_bytes(output.getvalue())


if __name__ == "__main__":
    package(Path(sys.argv[1]))
