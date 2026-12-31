import argparse
import html
import json
import re
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

EPCIS = "https://ref.gs1.org/standards/epcis/2.0.0/epcis-json-schema.json"
ROSTER = "https://www.imsglobal.org/spec/oneroster/v1p2/{}/bind/rest"
OPENAPI = re.compile(r'<pre\b[^>]*>\s*(\{\s*"openapi"\s*:\s*"3\.1\.0".*?\})\s*</pre>', re.S)
LIMIT = 16 * 1024 * 1024


def fetch(url):
    request = Request(url, headers={"User-Agent": "Duavia schema packaging"})
    with urlopen(request, timeout=60) as response:
        destination = urlsplit(response.url)
        if destination.scheme != "https" or destination.hostname != urlsplit(url).hostname:
            raise ValueError("Unexpected standards source")
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("Standards source exceeds the download limit")
    return data.decode("utf-8-sig")


def references(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "$ref":
                yield child
            else:
                yield from references(child)
    elif isinstance(value, list):
        for child in value:
            yield from references(child)


def oneroster(service):
    source = ROSTER.format(service)
    block, = OPENAPI.findall(fetch(source))
    document = json.loads(html.unescape(block))
    if document["info"]["version"] != "1.2":
        raise ValueError("Unexpected OneRoster version")
    definitions = document["components"]["schemas"]
    roots = sorted(set(references(document["paths"])))
    if not roots:
        raise ValueError("Missing OneRoster payloads")
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": f"OneRoster 1.2 {service}",
        "source": source,
        "license": document["info"]["license"],
        "definitions": definitions,
        "anyOf": [{"$ref": ref} for ref in roots],
    }


def save(output, filename, schema):
    for ref in references(schema):
        if not ref.startswith("#/definitions/") or ref.removeprefix("#/definitions/") not in schema["definitions"]:
            raise ValueError(f"Unresolved reference in {filename}")
    (output / filename).write_text(json.dumps(schema, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    folder = parser.parse_args().output
    folder.mkdir(parents=True, exist_ok=True)
    epcis = json.loads(fetch(EPCIS))
    if epcis["$id"] != EPCIS:
        raise ValueError("Unexpected EPCIS version")
    save(folder, "epcis-2.0.json", epcis)
    for service in ("rostering", "gradebook", "resource"):
        save(folder, f"oneroster-{service}.json", oneroster(service))


if __name__ == "__main__":
    main()
