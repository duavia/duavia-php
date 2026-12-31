import json

from . import masking, rest_transform, simulation
from .db import Fault
from .formats import unique
from .inbox import document, valid_id
from .mapped_input import extract
from .rest_delivery import request
from .rest_mapping import field_tree, validate_base, validate_path
from .shape import names, require


def mapping(shape, route, destination):
    direction, op, path, method = (route[k] for k in ("direction", "operation", "path", "method"))
    require(direction in ("inbound", "outbound") and op in ("create", "update", "delete"), "invalid-operation")
    fields = document(route["fields"])
    require(fields or method == "DELETE", "invalid-fields")
    segments = {}
    tree = field_tree(fields, segments)
    if direction == "outbound":
        base = validate_base(destination)
        validate_path(path, True)
        require(len(path) <= 1024 and len(base + path) <= 2048, "invalid-path")
        require(method in (("POST", "DELETE") if op == "delete" else ("POST", "PUT", "PATCH"))
                and (method != "DELETE" or "{id}" in path and not fields), "invalid-method")
        allowed = set(shape.operations["read"]["fields"])
        require("id" in allowed and fields.keys() <= allowed, "invalid-fields")
        granted = list(dict.fromkeys(["id", *fields]))
    else:
        require(method == "POST" and path == "" and op in shape.operations, "invalid-method")
        granted = shape.operations[op]["fields"]
        require(fields.keys() - {"id"} == set(granted) and (op == "create" or "id" in fields), "invalid-fields")
        require(op != "update" or granted, "empty-update")
    compiled = dict(tree=tree, segments=segments, route=path.split("{id}", 1))
    result = dict(object_key=shape.key, direction=direction, operation=op, method=method, path=path, fields=fields,
                  format="json", root="", compiled=compiled, transforms=route["transforms"])
    rest_transform.validate(result)
    return result, granted


def permissions(shape, routes, rule, destination, masks):
    grants, mappings = {}, {}
    if "read" in shape.operations:
        fields = names(shape.operations["read"]["fields"])
        require("id" in fields, "fields-denied")
        grants["inbound", "read"] = dict(direction="inbound", operation="read", fields=fields, record_filter=rule,
                                          masks=masking.validate(masks, fields))
    else:
        require(masks == {}, "invalid-mask")
    require(type(routes) is list and len(routes) <= 6, "invalid-mapping")
    for route in routes:
        item, fields = mapping(shape, route, destination)
        require(all(masks.get(key) == mask for key, mask in rest_transform.masks(item).items()), "invalid-mask")
        direction, op = pair = item["direction"], item["operation"]
        require(pair not in mappings, "invalid-mapping")
        grants[pair] = dict(direction=direction, operation=op, fields=fields, record_filter=rule)
        mappings[pair] = item
    require(grants and set(shape.operations) == {op for direction, op in grants if direction == "inbound"}, "permission")
    require(not rule or ("inbound", "create") not in grants, "partner-owner")
    return grants, mappings


def payload(text):
    require(type(text) is str and len(text) <= 16384, "invalid-document")
    return document(json.loads(text, object_pairs_hook=unique))


def scenario(cur, db, actor, shape, grants, mappings, destination, case):
    direction, op = pair = case["direction"], case["operation"]
    mapping = mappings.get(pair)
    if pair not in grants:
        return "deny", "denied", None
    read = ("inbound", "read")
    body = dict(definition=shape.definition, object_key=shape.key, direction=direction, operation=op,
                grants=[grant for key, grant in grants.items() if key in (pair, read)])
    data = payload(case["data"])
    prior = payload(case["current"])
    owner = grants[pair]["record_filter"]
    hidden = {"duaviaOwner": owner["value"]} if owner else {}
    if direction == "outbound":
        require("id" in data and data.keys() <= set(grants[pair]["fields"]), "fields-denied")
        body["current"] = data | hidden
    elif op == "read":
        body.update(fields=list(data), list=True)
    else:
        values = rest_transform.apply(mapping, extract(mapping["compiled"]["tree"], data), shape.definition)
        if op != "create" or "id" in values:
            body["external_id"] = valid_id(values.pop("id", None), 160)
        body.update(data=values, current=prior | hidden, expected=payload(case["expected"]))
    result = simulation.run(cur, db, actor.scope, body)
    if result["status"] != "allowed":
        return "conflict" if result["status"] == "conflict" else "deny", result["code"], None
    if direction == "outbound":
        masked = masking.apply(grants[read]["masks"], data)
        method, url, raw, _ = request(destination, {"mapping": mapping}, {"data": masked})
        return "allow", "ok", dict(method=method, url=url, body=json.loads(raw) if raw else None)
    return "allow", "ok", result.get("preview")


def scenarios(cur, db, actor, shape, grants, mappings, destination, cases):
    require(type(cases) is list and 0 < len(cases) <= 32, "ai-scenarios")
    results, covered = [], set()
    for case in cases:
        pair = case["direction"], case["operation"]
        require(case["outcome"] in ("allow", "deny", "conflict") and isinstance(case["title"], str)
                and 0 < len(case["title"]) <= 200, "ai-scenarios")
        try:
            status, code, preview = scenario(cur, db, actor, shape, grants, mappings, destination, case)
        except Fault as fault:
            if fault.status >= 500:
                raise
            status, code, preview = "deny", fault.code, None
        if status == "allow":
            covered.add(pair)
        results.append(dict(title=case["title"], outcome=case["outcome"], actual=status, code=code, preview=preview))
    return results, grants.keys() <= covered and all(r["actual"] == r["outcome"] for r in results)
