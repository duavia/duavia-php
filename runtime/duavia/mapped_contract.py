from .contract_shapes import event, expected_header, field, obj, ref
from .formats import TYPES
from .profile_contract import describe_profile
from .profiles import PROFILES
from .rest_mapping import field_tree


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
                props[part] = field(shape.fields[key])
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
            checks = fields.keys() & (set(rule.get("expected", [])) | set(rule.get("expectedOnChange", [])))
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
    api.document.setdefault("webhooks", {})[name] = {method: description}
