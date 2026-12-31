import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile


def fhir(folder):
    folder.mkdir(exist_ok=True, parents=True)
    for package, files in (
        ("fhir.schema.json", ("fhir.schema.json",)),
        ("fhir-all-xsd", ("fhir-single.xsd", "xml.xsd", "fhir-xhtml.xsd")),
    ):
        with urlopen(f"https://hl7.org/fhir/R4/{package}.zip", timeout=90) as response:
            with ZipFile(BytesIO(response.read())) as archive:
                for name in files:
                    (folder / name).write_bytes(archive.read(name))
    schema = json.loads((folder / "fhir.schema.json").read_bytes())
    print("HL7 FHIR R4 resources:", len(schema["oneOf"]))


def bundle(name):
    folder = Path(sys.argv[1])
    if name == "fhir":
        return fhir(folder / name)
    script = Path(__file__).with_name(f"standards_{name}.py")
    subprocess.run([sys.executable, str(script), str(folder if name == "json" else folder / name)], check=True)


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(bundle, ["fhir", "json", "iso", "peppol", "epcis"]))
