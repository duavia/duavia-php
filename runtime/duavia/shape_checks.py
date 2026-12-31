import json
from .shape import names, path, require, Shape
from .mysql_catalog import rows

TEXT = {"char", "varchar", "tinytext", "text", "mediumtext", "longtext"}
INT = {"tinyint": 8, "smallint": 16, "mediumint": 24, "int": 32, "bigint": 64}


def validate_relation(s, c, r):
    card = r.spec.get("cardinality")
    require(card in ("oneToOne", "manyToOne"), "multiplying-" + r.key)
    require(c.indexed(r.table, r.right, True), "missing-unique-" + r.key)
    for left, right in zip(r.left, r.right):
        a, b = c.col(r.parent, left), c.col(r.table, right)
        require(a["sqlType"] == b["sqlType"] and a["collationName"] == b["collationName"], "join-types-" + r.key)
        require(r.optional or not a["nullable"], "nullable-join-" + r.key)
    if r.owned:
        require(r.parent == s.root and card == "oneToOne" and r.optional
                and c.foreign(r.table, r.right, s.root, r.left) and c.indexed(s.root, r.left, True)
                and set(r.left) == set(s.identity + ([s.tenant] if s.tenant else [])), "ownership-" + r.key)
    else:
        require(c.indexed(r.parent, r.left, card == "oneToOne", s.identity if r.parent == s.root else []),
                "missing-reverse-index-" + r.key)
        require(c.foreign(r.parent, r.left, r.table, r.right) or r.optional and c.repeatable,
                "missing-foreign-key-" + r.key)


def source(s, c, value, raw):
    table, col = path(value)
    require(table in s.tables and s.tenants[table] != col, "foreign-source")
    if raw:
        owner = s.fields.get("duaviaOwner", {})
        if owner.get("internal") is True:
            require(value != owner.get("source"), "partner-owner")
        require(table != s.root or col not in s.identity, "private-key")
        for r in s.links.values():
            require(not (r.table == table and col in r.right or r.parent == table and col in r.left), "private-reference")
    return c.col(table, col)


def compatible(field, col):
    kind, sql = field.get("type"), col["type"]
    error = "incompatible-type-" + field["key"]
    if kind == "string":
        require(sql in TEXT and field.get("length", col["length"]) == col["length"], error)
        field["length"] = col["length"]
    elif kind == "integer":
        require(sql in INT, error)
        field.update(bits=INT[sql], unsigned=col["sqlType"].endswith(" unsigned"))
    elif kind == "decimal":
        require(sql == "decimal" and all(field.get(p, col[p]) == col[p] for p in ("precision", "scale")), error)
        for attr in ("precision", "scale"):
            if col[attr] is None:
                field.pop(attr, None)
            else:
                field[attr] = col[attr]
    elif kind == "boolean":
        require(col["sqlType"] == "bit(1)" or col["sqlType"].startswith("tinyint(1)"), error)
    elif kind == "datetime":
        require(sql in ("datetime", "timestamp"), error)
        field.update(fraction=col["fraction"], instant=sql == "timestamp")
    else:
        require(kind == "date" and sql == "date", error)


def validate_field(s, c, f, targets):
    key, kind = f["key"], f.get("type")
    if f.get("internal") is True:
        require(key == "duaviaOwner" and kind in ("string", "integer") and f.get("readOnly") is True
                and f.get("nullable") is True and not {"mapping", "calc", "target"} & f.keys()
                and s.binding(f) == path(f.get("source")), "partner-owner")
        compatible(f, source(s, c, f["source"], False))
        return
    if "calc" in f:
        calc = f["calc"]
        text = calc.get("op") == "concat"
        require(not {"target", "source", "mapping"} & f.keys() and len(calc.get("args", [])) >= 2
                and calc.get("op") in ("concat", "add", "subtract", "multiply")
                and kind == ("string" if text else "decimal")
                and calc.get("nulls") in ("propagate", "empty" if text else "zero"), "invalid-calculation-" + key)
        for arg in calc["args"]:
            t = source(s, c, arg, True)["type"]
            require(t in TEXT if text else t in INT or t == "decimal", "invalid-operand-" + key)
        return
    col = source(s, c, f.get("source"), "mapping" not in f)
    table, column = path(f["source"])
    relation = s.links.get(table)
    if key == "id":
        require(kind == "string" and table == s.root and column in s.identity and "target" not in f, "invalid-id")
        return
    if "mapping" in f:
        link = s.reference(f)
        found = rows(c.db, "SELECT definition FROM ixl_objects WHERE object_key=%s AND definition IS NOT NULL", link.target)
        require(found and kind == "string", "missing-reference-" + link.target)
        ref = Shape(json.loads(found[0]["definition"]))
        require(ref.root == link.table and ref.tenant == s.tenants[link.table]
                and ref.identity == [k for k in link.right if k != ref.tenant], "reference-mismatch-" + link.key)
    else:
        compatible(f, col)
    require(f.get("nullable") or not col["nullable"] and not (relation and relation.optional), "nullability-" + key)
    if "target" in f:
        require(not f.get("readOnly") and f["target"] == f["source"] and f["target"] not in targets
                and not (col["generated"] or col["autoIncrement"]) and (not relation or relation.owned)
                and (not f.get("nullable") or col["nullable"] or relation), "invalid-target-" + key)
        targets.add(f["target"])


def validate(s, c):
    c.privileges(s)
    require(c.indexed(s.root, s.local_key, True), "missing-unique-key-" + s.root)
    for column in s.local_key:
        require(not c.col(s.root, column)["nullable"], "nullable-identity-" + column)
    if s.tenant:
        tenant = c.col(s.root, s.tenant)
        require(not tenant["nullable"] and (tenant["type"] in INT or
                (tenant["collationName"] or "").endswith("_bin") and tenant["length"] <= 96), "invalid-tenant")
    for row in rows(c.db, "SELECT definition FROM ixl_objects WHERE object_key=%s AND definition IS NOT NULL", s.key):
        old = Shape(json.loads(row["definition"]))
        require((old.root, old.identity, old.tenant) == (s.root, s.identity, s.tenant), "identity-change-" + s.key)
        owner = old.fields.get("duaviaOwner", {})
        if owner.get("internal") is True:
            current = s.fields.get("duaviaOwner", {})
            require(current.get("internal") is True and current.get("source") == owner["source"]
                    and current.get("type") == owner["type"], "partner-owner")
    for table in s.tables:
        for fk in c.table(table)["foreignKeys"]:
            require(not {fk["onUpdate"], fk["onDelete"]} & {"CASCADE", "SET NULL", "SET DEFAULT"}, "cascade-" + fk["name"])
    for link in s.links.values():
        validate_relation(s, c, link)
    targets = set()
    for field in s.fields.values():
        validate_field(s, c, field, targets)
    public = {key for key, field in s.fields.items() if field.get("internal") is not True}
    for op, rule in s.operations.items():
        fields = set(names(rule.get("fields", [])))
        require(set(names(rule.get("required", []))) <= fields <= public, "unknown-field")
        if op in ("read", "export"):
            for kind in ("filters", "sort"):
                require(set(names(rule.get(kind, []))) <= fields, "unknown-query-field")
            continue
        require(op in ("create", "update", "delete") and s.definition.get("writesConfirmed") is True, "writes-unconfirmed")
        require(not fields if op == "delete" else all("target" in s.fields[k] for k in fields), "read-only-field")
        require(set(names(rule.get("expectedOnChange", []))) <= fields, "invalid-expected")
        require(set(s.preconditions) <= set(s.operations.get("read", {}).get("fields", [])), "unreadable-expected")
    if "create" in s.operations:
        require(len(s.identity) == 1 and c.col(s.root, s.identity[0])["autoIncrement"], "generated-identity-required")
        covered = {s.fields[k]["target"] for k in s.operations["create"].get("required", [])}
        for t in s.tables:
            r = s.links.get(t)
            if r and not r.owned:
                continue
            for col in c.table(t)["columns"]:
                n = col["name"]
                if col["generated"] or col["autoIncrement"] or col["nullable"] or col["defaultValue"] is not None:
                    continue
                require(n == s.tenants[t] or r and n in r.right or t + "." + n in covered, f"required-target-{t}-{n}")
