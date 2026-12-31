from .contract_shapes import event, expected_header, field, obj, ref
from .formats import TYPES
from .profile_contract import describe_profile
from .profiles import PROFILES
from .rest_mapping import field_tree
from .shape import expected_fields


def mapped_field(definition, mapping, key):
    rule = mapping.get("transforms", {}).get(key)
    if not rule:
        return field(definition)
    op = rule["op"]
    if op in ("split", "join"):
        schema = {"type": ["array"], "maxItems": 4096, "items": {"type": "string" if op == "split" else ["string", "number", "boolean"]}}
    elif mapping["direction"] == "inbound" and op in ("formula", "currency", "if", "concat"):
        schema = {"type": ["string", "number", "boolean"] if op in ("if", "concat") else ["string", "number"]}
    else:
        schema = {"type": ["string"]}
    if definition.get("nullable"):
        schema["type"].append("null")
    return schema


def payload(shape, mapping, fields, required):
    def model(tree):
        props, keys = {}, []
        for part, key in tree.items():
            if isinstance(key, dict):
                child = model(key)
                props[part] = child
                if child.get("required"):
                    keys.append(part)
            else:
                props[part] = mapped_field(shape.fields[key], mapping, key)
                if key in required:
                    keys.append(part)
        return obj(props, *keys)

    fmt = mapping["format"]
    if fmt in PROFILES and fmt != "ixl":
        schema = describe_profile(mapping, fields, required)
    else:
        schema = model(field_tree(fields))
        if fmt == "xml":
            schema["xml"] = {"name": mapping["root"]}
        if fmt == "ixl":
            rule = shape.operations.get(mapping["operation"], {})
            checks = fields.keys() & expected_fields(rule)
            old = {fields[k]: field(shape.fields[k]) for k in checks}
            needed = set(rule.get("expected", [])) & checks
            previous = obj(old, *(fields[k] for k in needed)) if old else None
            schema = event(shape.key, mapping["operation"], schema, previous)
    media = [TYPES[fmt]]
    if mapping["direction"] == "inbound":
        media.extend(PROFILES.get(fmt, {}).get("accepts", ()))
    return {"required": True, "content": {key: {"schema": schema} for key in media}}


def inbound(api, shape, mapping, writable, required, expected, mandatory):
    op = mapping["operation"]
    allowed = writable | mandatory if mapping["format"] == "ixl" else writable
    fields = {k: v for k, v in mapping["fields"].items() if k == "id" or k in allowed}
    if mapping["format"] == "ixl" and not mandatory <= fields.keys():
        return
    need = required | ({"id"} if op != "create" or mapping["format"] == "ixl" else set())
    if not need <= fields.keys() or (op == "update" and not writable.intersection(fields)):
        return
    name = shape.key + "." + op
    path = "/mapped/" + shape.key + "/" + op
    params = api.route("post", path, name + ".mapped")
    if expected and mapping["format"] != "ixl":
        params.append(expected_header(ref(name + ".Expected"), bool(mandatory)))
    api.paths[path]["post"]["requestBody"] = payload(shape, mapping, fields, need)


def outbound(api, shape, mapping):
    name = shape.key + "." + mapping["operation"] + ".mapped"
    method = mapping["method"].lower()
    description = {"parameters": [ref("Idempotency-Key", "parameters")], "security": [{"bearer": []}],
                   "responses": {"2XX": {"description": "Accepted by recipient"}}}
    if method != "delete":
        fields = mapping["fields"]
        description["requestBody"] = payload(shape, mapping, fields, set(fields))
        connector = mapping.get("connector")
        if connector:
            description["x-connector"] = connector
            if connector == "salesforce":
                del description["parameters"]
            media = description["requestBody"]["content"]["application/json"]
            if connector == "sap" and mapping["operation"] == "create":
                media["schema"]["properties"]["BusinessPartnerCategory"] = {"const": "2"}
                media["schema"]["required"].append("BusinessPartnerCategory")
            if connector == "shopify":
                data = media["schema"]
                if mapping["operation"] == "update":
                    data["properties"]["id"] = {"type": "string"}
                    data["required"].append("id")
                media["schema"] = obj({"query": {"type": "string"}, "variables": obj({"input": data}, "input")},
                                      "query", "variables")
            if connector in ("shopify", "woocommerce"):
                scheme = ({"type": "apiKey", "in": "header", "name": "X-Shopify-Access-Token"}
                          if connector == "shopify" else {"type": "http", "scheme": "basic"})
                api.document["components"]["securitySchemes"][connector] = scheme
                description["security"] = [{connector: []}]
    api.document.setdefault("webhooks", {})[name] = {method: description}
