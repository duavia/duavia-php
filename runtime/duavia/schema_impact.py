import json

from .schema_impact_rules import TYPES, SEVERITY, classify, dependencies, operation_fields, predicate_fields, proposal
from .shape import Shape, name, require


def options(metadata):
    keys = ("name", "type", "sqlType", "nullable", "length", "precision", "scale", "fraction")
    return dict(types=TYPES, tables=[dict(name=t["name"], columns=[{k: c.get(k) for k in keys}
                                                                for c in t["columns"]])
                                    for t in metadata["tables"]])


def routes(cur, objects):
    cur.execute("""SELECT p.scope_id,p.connection_id,c.connection_key,p.direction,p.operation,p.object_key,
                   p.fields,p.record_filter FROM ixl_permissions p JOIN ixl_connections c USING(scope_id,connection_id)
                   WHERE p.object_key IN %s ORDER BY p.scope_id,c.connection_key,p.direction,p.operation""",
                (tuple(objects),))
    items = {}
    for row in cur.fetchall():
        key = (row["object_key"], row["scope_id"], row["connection_id"], row["direction"], row["operation"])
        items[key] = dict(connection=row["connection_key"], fields=set(json.loads(row["fields"])),
                          filters=predicate_fields(json.loads(row["record_filter"]) if row["record_filter"] else None))
    cur.execute("""SELECT m.scope_id,m.connection_id,c.connection_key,m.direction,m.operation,m.object_key,
                   m.fields,m.format FROM ixl_rest_mappings m JOIN ixl_connections c USING(scope_id,connection_id)
                   WHERE m.object_key IN %s""", (tuple(objects),))
    for row in cur.fetchall():
        key = (row["object_key"], row["scope_id"], row["connection_id"], row["direction"], row["operation"])
        entry = items.setdefault(key, dict(connection=row["connection_key"], fields=set(), filters=set()))
        mapping = json.loads(row["fields"])
        entry["mapping"] = set(mapping["paths"] if isinstance(mapping.get("compiled"), dict)
                               or row["format"] == "ngds" else mapping)
        entry["format"] = row["format"]
    return items


def affected_connections(items, objects):
    for (key, scope, connection, direction, op), grant in items.items():
        result, shape = objects[key]
        fields = set(result["fields"])
        operation = shape.operations.get(op, {})
        read = items.get((key, scope, connection, "inbound", "read"), {})
        filters = grant["filters"].copy()
        granted = grant["fields"].copy()
        if direction == "outbound" or op == "export":
            filters.update(read.get("filters", set()))
            granted.intersection_update(read.get("fields", set()))
        matched = fields & (filters | granted | grant.get("mapping", set()))
        if op in ("create", "update", "delete"):
            matched.update(fields.intersection(operation.get("expected", [])))
            matched.update(fields.intersection(operation.get("expectedOnChange", [])))
        structural = result["dependency"] in ("table", "identity", "relations")
        required = result["required"] and op == "create" and direction == "inbound"
        if not (structural or required or matched):
            continue
        severity = result["status"] if structural or required else max(
            (result["fields"][field] for field in matched), key=SEVERITY.get)
        result["connections"].append(dict(scope_id=scope, connection=grant["connection"], direction=direction,
                                          operation=op, fields=sorted(matched), status=severity,
                                          filter=bool(fields & filters), format=grant.get("format")))


def describe(shape, table, column, change, candidate):
    fields, structural = dependencies(shape, table, column)
    create = shape.operations.get("create")
    writes = shape.root == table or table in shape.links and shape.links[table].owned
    required = (change == "requireValue" and create is not None and writes and candidate.get("defaultValue") is None
                and not (candidate.get("generated") or candidate.get("autoIncrement") or structural)
                and not any(k in create.get("required", []) and f.get("target") == table + "." + column
                            for k, f in shape.fields.items()))
    if not (structural or fields or required):
        return None
    ratings = {k: classify(shape.fields[k], dep, change, candidate) for k, dep in fields.items()}
    levels = list(ratings.values())
    if structural:
        levels.append(classify({}, structural, change, candidate))
    if required:
        levels.append("affected")
    operations = [op for op, rule in shape.operations.items()
                  if structural or fields.keys() & operation_fields(rule) or op == "create" and required]
    return dict(object_key=shape.key, dependency=structural or ("calculation" if "calculation" in fields.values()
                                                              else "fields"),
                fields=ratings, required=required, status=max(levels, key=SEVERITY.get),
                operations=operations, connections=[])


def action(cur, db, user, action, body):
    user.require("Admin", True)
    metadata = db.metadata()
    if action == "impactOptions":
        return options(metadata)
    require(action == "impactRun", "action")
    table, change = name(body.get("table")), body.get("change")
    require(change in ("dropTable", "dropColumn", "renameTable", "renameColumn", "allowNull", "requireValue", "type"),
            "invalid-fields")
    entry = next((item for item in metadata["tables"] if item["name"] == table), None)
    require(entry, "invalid-source")
    column, candidate = None, {}
    if change not in ("dropTable", "renameTable"):
        column = name(body.get("column"))
        before = next((c for c in entry["columns"] if c["name"] == column), None)
        require(before, "invalid-source")
        candidate = proposal(before, body)
    cur.execute("""SELECT definition,status FROM ixl_objects WHERE definition IS NOT NULL ORDER BY object_key""")
    objects = {}
    for row in cur.fetchall():
        shape = Shape(json.loads(row["definition"]))
        result = describe(shape, table, column, change, candidate)
        if result:
            result["state"] = row["status"]
            objects[shape.key] = result, shape
    if objects:
        affected_connections(routes(cur, objects), objects)
    return dict(objects=[result for result, _ in objects.values()], proposed=candidate.get("sqlType"))
