import json

from .shape import require
from .db import ROOT


def structure(**properties):
    return dict(type="object", properties=properties, required=list(properties), additionalProperties=False)


def collection(items):
    return dict(type="array", items=items)


def configure(contract, integration):
    require(isinstance(integration, dict) and set(integration) == {"partner", "documentation", "access"}, "ai-selection")
    partner, documentation = integration["partner"], integration["documentation"]
    require(isinstance(partner, str) and partner.isprintable() and partner.strip() == partner and 0 < len(partner) <= 96
            and integration["access"] in ("own", "all"), "partner-invalid")
    require(isinstance(documentation, str) and documentation.strip() and "\0" not in documentation
            and len(documentation.encode()) <= 262144, "ai-document")
    context = json.loads(contract["input"])
    require(context["description"].strip(), "ai-selection")
    contract["input"] = json.dumps({**context, **integration}, ensure_ascii=False)
    fmt = contract["text"]["format"]
    base = fmt["schema"]["properties"]
    spec = json.loads((ROOT / "contracts" / "ai-integration.json").read_text(encoding="utf-8"))
    fields = {k: v for k, v in base.items() if k != "partner"}
    owner = fields["ownership"]["properties"]
    owner["mode"]["enum"] = [integration["access"]]
    if integration["access"] == "all":
        for field in ("source", "lookup"):
            owner[field]["enum"] = [""]
    obj = structure(**fields, **spec["extensions"])
    fmt.update(name="duavia_integration", schema=structure(objects=collection(obj)))
    contract["max_output_tokens"] = 16384
    contract["instructions"] = spec["instructions"]
