import json
import re
from urllib.parse import unquote, urlsplit

from .access import Access
from .db import Fault
from .inbox import document, valid_id
from . import profile_ngds, profiles
from .standard_documents import check_mapping
from .shape import name, require

COLUMNS = "object_key,direction,operation,method,path,fields,format,root"
WHERE = "scope_id=%s AND connection_id=%s AND object_key=%s AND direction=%s AND operation=%s"
SEGMENT = re.compile(r"[A-Za-z0-9._~!$&'()*+,=:@-]+")
EXTERNAL = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")


def _unpack(row):
    stored = json.loads(row["fields"])
    if row["format"] == "ngds":
        return {**row, "fields": stored["paths"], "schema": stored["schema"]}
    return {**row, "fields": stored}


def lookup(db, scope, connection, key, direction, operation):
    with db.sql().cursor() as cur:
        cur.execute(f"SELECT {COLUMNS} FROM ixl_rest_mappings WHERE {WHERE}",
                    (scope, connection, key, direction, operation))
        row = cur.fetchone()
    return _unpack(row) if row else None


def has_outbound(db, scope, connection, key):
    with db.sql().cursor() as cur:
        cur.execute("""SELECT 1 FROM ixl_rest_mappings WHERE scope_id=%s AND connection_id=%s
                     AND object_key=%s AND direction='outbound' LIMIT 1""", (scope, connection, key))
        return bool(cur.fetchone())


def validate_path(path, placeholder):
    require(isinstance(path, str) and path.startswith("/") and "//" not in path, "invalid-path")
    parts = path.strip("/").split("/") if path != "/" else []
    require(parts.count("{id}") <= int(placeholder), "invalid-path")
    for segment in parts:
        if segment == "{id}":
            continue
        require(SEGMENT.fullmatch(re.sub(r"%[0-9a-fA-F]{2}", "a", segment)), "invalid-path")
        try:
            text = unquote(segment, errors="strict")
        except UnicodeDecodeError:
            raise Fault(422, "invalid-path") from None
        require(text.isprintable() and text not in (".", "..")
                and not any(c in text for c in "/\\{}?#%"), "invalid-path")


def validate_base(url):
    require(isinstance(url, str) and re.fullmatch(r"https://[!-~]+", url)
            and not any(c in url for c in ("?", "#", "\\")), "invalid-endpoint")
    try:
        parsed = urlsplit(url)
        require(parsed.hostname and parsed.username is None and parsed.port in (None, 443), "invalid-endpoint")
    except ValueError:
        raise Fault(422, "invalid-endpoint") from None
    if parsed.path:
        validate_path(parsed.path, False)
    return url.rstrip("/")


def field_tree(fields):
    result = {}
    for key, path in fields.items():
        require(isinstance(path, str) and len(path) <= 512, "invalid-fields")
        parts = path.split(".")
        require(len(parts) <= 16 and all(EXTERNAL.fullmatch(p) for p in parts), "invalid-fields")
        node = result
        for part in parts[:-1]:
            node = node.setdefault(part, {})
            require(isinstance(node, dict), "invalid-fields")
        require(parts[-1] not in node, "invalid-fields")
        node[parts[-1]] = key
    return result


def project(fields, data):
    if fields.keys() - data.keys():
        raise Fault(422, "invalid-fields")

    def build(tree):
        return {part: build(node) if isinstance(node, dict) else data[node] for part, node in tree.items()}

    return build(field_tree(fields))


def _connection(cur, scope, connection, lock=False):
    cur.execute("""SELECT channel,destination,queue_url FROM ixl_connections
        WHERE scope_id=%s AND connection_id=%s""" + (" FOR UPDATE" if lock else ""), (scope, connection))
    route = cur.fetchone()
    if not route:
        raise Fault(404, "connection")
    return route


def options(cur, db, actor, body):
    actor.require("Admin")
    document(body, {"connection_id"})
    connection = valid_id(body.get("connection_id"))
    _connection(cur, actor.scope, connection)
    cur.execute(f"""SELECT {COLUMNS} FROM ixl_rest_mappings WHERE scope_id=%s AND connection_id=%s
                    ORDER BY object_key,direction,operation""", (actor.scope, connection))
    items = [_unpack(row) for row in cur.fetchall()]
    for item in items:
        if item["format"] == "ngds":
            item["profile"] = profile_ngds.describe(item["schema"])
    cur.execute("""SELECT object_key,label,definition FROM ixl_objects
                   WHERE status='active' AND definition IS NOT NULL ORDER BY object_key""")
    objects = [{**row, "definition": json.loads(row["definition"])} for row in cur.fetchall()]
    return dict(items=items, objects=objects, profiles=profiles.catalog())


def _validate(mapping, definition, route):
    from .formats import validate_format
    method, path, op = mapping["method"], mapping["path"], mapping["operation"]
    fields = document(mapping["fields"])
    operations = definition["operations"]
    if mapping["direction"] == "inbound":
        require(method == "POST" and path == "", "invalid-mapping")
        require(op in operations and op != "export", "invalid-operation")
        rule = operations[op]
        allowed = set(rule.get("fields", [])) if op != "delete" else set()
        require(set(rule.get("required", [])) <= fields.keys(), "invalid-fields")
        require(op == "create" or "id" in fields, "invalid-fields")
        require(op != "update" or allowed.intersection(fields), "invalid-fields")
        if mapping["format"] == "ixl":
            expected = set(rule.get("expected", []))
            require(expected <= fields.keys(), "invalid-fields")
            allowed.update(expected)
        allowed.add("id")
    else:
        require(route["channel"] == "https" or route["channel"] == "aws" and route["queue_url"], "invalid-endpoint")
        base = validate_base(route["destination"])
        validate_path(path, True)
        require(len(path) <= 1024 and len(base + path) <= 2048, "invalid-path")
        methods = ("POST", "DELETE") if op == "delete" else ("POST", "PUT", "PATCH")
        require(method in methods, "invalid-mapping")
        if method == "DELETE":
            require(op == "delete" and "{id}" in path and not fields, "invalid-mapping")
        allowed = set(operations.get("read", {}).get("fields", []))
        if op == "export":
            allowed &= set(operations.get("export", {}).get("fields", []))
    require((fields or method == "DELETE") and fields.keys() <= allowed, "invalid-fields")
    field_tree(fields)
    validate_format(mapping)
    if mapping["format"] == "ixl":
        require(set(fields.values()) <= allowed, "invalid-fields")
    check_mapping(mapping, definition)


def save(cur, db, actor, body):
    actor.require("Admin")
    document(body, {"connection_id", "remove", "schema", *COLUMNS.split(",")})
    require(type(body.get("remove", False)) is bool, "invalid-mapping")
    connection = valid_id(body.get("connection_id"))
    key, direction, operation = name(body.get("object_key")), body.get("direction"), body.get("operation")
    require(direction in ("inbound", "outbound"), "invalid-mapping")
    require(operation in ("create", "update", "delete") or direction == "outbound" and operation == "export",
            "invalid-operation")
    route = _connection(cur, actor.scope, connection, True)
    ids = actor.scope, connection, key, direction, operation
    if body.get("remove") is True:
        cur.execute(f"DELETE FROM ixl_rest_mappings WHERE {WHERE}", ids)
        if not cur.rowcount:
            raise Fault(404, "not-found")
        return {}
    mapping = {field: body.get(field) for field in COLUMNS.split(",")}
    stored = mapping["fields"]
    if mapping["format"] == "ngds":
        mapping["schema"] = body.get("schema")
        stored = dict(paths=stored, schema=mapping["schema"])
    else:
        require("schema" not in body, "invalid-format")
    _validate(mapping, Access(db).definition(key), route)
    cur.execute(f"""INSERT INTO ixl_rest_mappings(scope_id,connection_id,{COLUMNS})
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) AS fresh ON DUPLICATE KEY UPDATE
        method=fresh.method,path=fresh.path,fields=fresh.fields,format=fresh.format,root=fresh.root""",
        (*ids, mapping["method"], mapping["path"], json.dumps(stored), mapping["format"], mapping["root"]))
    return mapping
