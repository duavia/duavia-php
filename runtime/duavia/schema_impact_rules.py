from .db import Fault
from .field_types import INT, TEXT, compatible
from .shape import require

TYPES = (*INT, "char", "varchar", "tinytext", "text", "mediumtext", "longtext",
         "decimal", "bit", "date", "datetime", "timestamp")
TEXT_LENGTHS = {"tinytext": 255, "text": 65535, "mediumtext": 16777215, "longtext": 4294967295}
SEVERITY = {"compatible": 0, "review": 1, "affected": 2}


def proposal(column, body):
    change = body["change"]
    if change != "type":
        return column
    spec = body.get("next")
    require(type(spec) is dict and spec.get("type") in TYPES, "invalid-fields")
    kind = spec["type"]

    def number(key, low, high):
        value = spec.get(key)
        require(type(value) is int and low <= value <= high, "invalid-fields")
        return value

    result = dict(column, type=kind, sqlType=kind)
    if kind in INT:
        if spec.get("unsigned") is True:
            result["sqlType"] += " unsigned"
    elif kind == "bit":
        result["sqlType"] = "bit(1)"
    elif kind in TEXT:
        if kind in TEXT_LENGTHS:
            result["length"] = TEXT_LENGTHS[kind]
        else:
            result["length"] = number("length", 1, 4294967295)
            result["sqlType"] += f'({result["length"]})'
    elif kind == "decimal":
        result["precision"] = number("precision", 1, 1000)
        result["scale"] = number("scale", 0, result["precision"])
        result["sqlType"] += f'({result["precision"]},{result["scale"]})'
    elif kind in ("datetime", "timestamp"):
        result["fraction"] = number("fraction", 0, 6)
        result["sqlType"] += f'({result["fraction"]})'
    return result


def dependencies(shape, table, column):
    if table not in shape.tables:
        return {}, None
    if not column:
        return {}, "table"
    if shape.root == table and column in shape.local_key or shape.tenants[table] == column:
        return {}, "identity"
    for link in shape.links.values():
        if link.table == table and column in link.right or link.parent == table and column in link.left:
            return {}, "relations"
    fields = {}
    for key, field in shape.fields.items():
        if "calc" in field:
            if [table, column] in shape.binding(field, "args"):
                fields[key] = "calculation"
        elif shape.binding(field) == [table, column] or field.get("target") == table + "." + column:
            fields[key] = "fields"
    return fields, None


def classify(field, dependency, change, column):
    if change in ("dropColumn", "dropTable", "renameTable", "renameColumn"):
        return "affected"
    if dependency == "identity":
        return "affected" if change == "allowNull" else "review"
    if dependency == "relations":
        return "review"
    if change == "allowNull":
        return "compatible" if field.get("nullable") else "affected"
    if change == "requireValue":
        return "affected" if field.get("nullable") and field.get("target") else "compatible"
    if dependency == "calculation":
        text = field["calc"]["op"] == "concat"
        valid = column["type"] in TEXT if text else column["type"] in INT or column["type"] == "decimal"
        return "review" if valid else "affected"
    if field.get("mapping"):
        return "review"
    try:
        compatible(dict(field), column, field)
    except Fault:
        return "affected"
    return "compatible"


def predicate_fields(rule):
    if not rule:
        return set()
    if "field" in rule:
        return {rule["field"]}
    return {key for child in rule.get("and", rule.get("or", [])) for key in predicate_fields(child)}


def operation_fields(rule):
    return {key for prop in ("fields", "required", "filters", "sort", "expected", "expectedOnChange")
            for key in rule.get(prop, [])}
