import json

from jsonschema import Draft202012Validator

from .contract_shapes import obj
from .db import Fault
from .mysql_catalog import rows
from .shape import require


def cursor(db, client, context, value):
    if value is None:
        return None
    try:
        record = json.loads(db.open(value))
        if isinstance(record, list) and len(record) == 3 and record[:2] == [list(client), context]:
            return record[2]
    except (Fault, ValueError, AttributeError):
        pass
    raise Fault(400, "invalid-cursor")


def next_cursor(db, client, context, value):
    return db.seal(json.dumps([client, context, value])) if value is not None else None


def request_status(db, scope, connection, identifier):
    found = rows(db.sql(), """SELECT i.result,i.status FROM ixl_inbox i JOIN ixl_permissions p
        USING(scope_id,connection_id,object_key,operation) WHERE i.scope_id=%s AND i.connection_id=%s
        AND i.request_id=%s AND p.direction='inbound'""", scope, connection, identifier)
    if not found:
        raise Fault(404, "not-found")
    row = found[0]
    return json.loads(row["result"]) if row["result"] else dict(request_id=identifier, status=row["status"])


def local_schema(schema, components):
    definitions = {}

    def convert(item):
        if isinstance(item, list):
            return [convert(child) for child in item]
        if not isinstance(item, dict):
            return item
        if "$ref" in item:
            name = item["$ref"].removeprefix("#/components/schemas/")
            if name not in definitions:
                definitions[name] = {}
                definitions[name] = convert(components["schemas"][name])
            return {"$ref": "#/$defs/" + name}
        return {key: convert(child) for key, child in item.items()}

    result = convert(schema)
    if definitions:
        result["$defs"] = definitions
    return result


def arguments(op, components, sandbox):
    props, required = {}, []
    for param in op["parameters"]:
        if "$ref" in param:
            param = components["parameters"][param["$ref"].split("/")[-1]]
        name = param["name"]
        if sandbox and name == "cursor":
            continue
        if name == "Idempotency-Key":
            if sandbox:
                continue
            name = "idempotency_key"
        if name == "IXL-Expected":
            name = "expected"
            props[name] = param["schema"]["contentSchema"]
        elif "content" in param:
            props[name] = param["content"]["application/json"]["schema"]
        else:
            props[name] = param["schema"]
        if param.get("required"):
            required.append(name)
    if "requestBody" in op:
        body = op["requestBody"]["content"]["application/json"]["schema"]
        command = components["schemas"][body["$ref"].split("/")[-1]]
        props.update(command["properties"])
        required.extend(command["required"])
    return local_schema(obj(props, *required), components)


def tools(spec, sandbox=False):
    for path, methods in sorted(spec["paths"].items()):
        if not path.startswith("/objects/") and path != "/requests/{request_id}":
            continue
        for verb, op in sorted(methods.items()):
            read = verb == "get"
            hints = dict(readOnlyHint=read, destructiveHint=verb in ("patch", "delete"),
                         idempotentHint=True, openWorldHint=not read)
            yield dict(name=op["operationId"], description=f"{verb.upper()} /api{path}", annotations=hints,
                       inputSchema=arguments(op, spec["components"], sandbox))


def validate(tool, args):
    require(isinstance(args, dict), "invalid-arguments")
    try:
        valid = Draft202012Validator(tool["inputSchema"]).is_valid(args)
    except RecursionError:
        valid = False
    require(valid, "invalid-arguments")


def invoke(db, client, name, args, run):
    if name == "requestStatus":
        return request_status(db, *client, args["request_id"])
    key, op = name.split(".")
    if op == "one":
        return run(db, op, [*client, key, args["external_id"]])
    if op == "list":
        filters, sort = args.get("filters"), args.get("sort")
        context = [name, filters, sort]
        after = cursor(db, client, context, args.get("cursor"))
        page = run(db, "scan", [*client, key, filters, sort, after, args.get("limit", 50)])
        return dict(items=page["items"], next_cursor=next_cursor(db, client, context, page["next"]))
    idem = args["idempotency_key"]
    require("," not in idem, "idempotency-key")
    return run(db, "receive", [*client, idem, key, op, args.get("external_id"),
                                args.get("data", {}), args.get("expected", {})])
