from .contract_shapes import array, obj
from . import profile_ngds
from .profiles import descriptor


def json_model(profile, required):
    def build(node):
        if isinstance(node, str):
            kind = "boolean" if node in profile["booleans"] else "string"
            return {"type": kind, "x-field": node}, node in required
        if isinstance(node, tuple):
            return {"enum": list(node)}, True
        if isinstance(node, list):
            child, needed = build(node[0])
            return array(child, 1), needed
        props, keys = {}, []
        mandatory = False
        for key, part in node.items():
            props[key], needed = build(part)
            if needed:
                keys.append(key)
                mandatory |= not isinstance(part, tuple)
        return obj(props, *keys), mandatory

    return build(profile["model"])[0]


def xml_model(model):
    def describe(token):
        return {"type": "string", "x-field": token[1:]} if token.startswith("$") else {"const": token}

    def build(node):
        prefix, _, name = node.name.rpartition(":")
        xml = dict(name=name, namespace=model.namespaces[prefix])
        if prefix:
            xml["prefix"] = prefix
        if isinstance(node.content[0], str):
            result = describe(node.content[0])
            if node.attrs:
                result["x-xml-attributes"] = {k: describe(v) for k, v in node.attrs.items()}
        else:
            children = {c.name: build(c) for c in node.content}
            result = obj(children, *(c.name for c in node.content if not c.when))
        return dict(result, xml=xml)

    return build(model.schema)


def insurance_model(schema, paths):
    properties = dict(schema["properties"])
    required = set(schema.get("required", ()))
    children = {}
    for path in paths:
        name, _, rest = path.partition(".")
        required.add(name)
        if rest:
            children.setdefault(name, set()).add(rest)
    for name, nested in children.items():
        properties[name] = insurance_model(properties[name], nested)
    return dict(schema, properties=properties, required=sorted(required))


def describe_profile(mapping, fields, required):
    fmt = mapping["format"]
    profile = descriptor(fmt)
    required_paths = set(profile["required"])
    if mapping["direction"] == "inbound":
        required_paths.update(fields[k] for k in required)
    if fmt in profile_ngds.INSURANCE:
        result = insurance_model(profile_ngds.INSURANCE[fmt][1], required_paths)
    elif "model" in profile:
        if isinstance(profile["model"], dict):
            result = json_model(profile, required_paths)
        else:
            result = xml_model(profile["model"])
    elif profile["media"].endswith("xml"):
        result = {"type": "string", "contentMediaType": profile["media"]}
    else:
        result = {"type": "object"}
    return {**result, "title": profile["label"], "x-duavia-profile": fmt}
