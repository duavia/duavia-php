from .contract_shapes import expected_header, field, obj, ref
from .formats import TYPES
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

    schema = model(field_tree(fields))
    if mapping["format"] == "xml":
        schema["xml"] = {"name": mapping["root"]}
    return {"required": True, "content": {TYPES[mapping["format"]]: {"schema": schema}}}


def inbound(api, shape, mapping, writable, required, expected, mandatory):
    op = mapping["operation"]
    fields = {k: v for k, v in mapping["fields"].items() if k == "id" or k in writable}
    need = required | ({"id"} if op != "create" else set())
    if not need <= fields.keys() or (op == "update" and len(fields) < 2):
        return
    name = shape.key + "." + op
    path = "/mapped/" + shape.key + "/" + op
    params = api.route("post", path, name + ".mapped")
    if expected:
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
