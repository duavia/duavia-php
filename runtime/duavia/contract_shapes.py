def obj(fields, *required):
    result = {"type": "object", "properties": fields, "additionalProperties": False}
    if required:
        result["required"] = sorted(set(required))
    return result


def ref(name, section="schemas"):
    return {"$ref": f"#/components/{section}/{name}"}


def array(item, limit=None):
    value = {"type": "array", "items": item}
    if limit:
        value.update(minItems=1, maxItems=limit)
    return value


def page(item):
    return obj({"items": array(item), "next_cursor": {"type": ["string", "null"]}}, "items", "next_cursor")


def field(definition, nullable=True):
    kind = definition["type"]
    base = kind if kind in {"integer", "boolean"} else "string"
    result = {"type": [base, "null"] if nullable and definition.get("nullable") else base}
    if definition.get("mapping"):
        result.update(minLength=1, maxLength=160)
    elif kind == "string" and definition.get("length"):
        result["maxLength"] = definition["length"]
    elif kind in {"date", "datetime"}:
        result["format"] = "date" if kind == "date" else "date-time"
    elif kind == "decimal":
        precision, scale = definition.get("precision", 65), definition.get("scale")
        whole = max(1, precision - (scale or 0))
        suffix = r"(\.[0-9]+)?" if scale is None else rf"\.[0-9]{{{scale}}}" if scale else ""
        result["pattern"] = f"^-?[0-9]{{1,{whole}}}{suffix}$"
        result["x-precision"] = precision
        if scale is not None:
            result["x-scale"] = scale
    return result


def projection(shape, names, required):
    return obj({name: field(shape.fields[name]) for name in sorted(names)}, *required)


def event(key, operation, data, expected=None):
    fields = {name: ref("Identifier") for name in ("event_id", "root_event_id", "correlation_id", "delivery_id")}
    fields.update(object_key={"const": key}, operation={"const": operation}, data=data)
    if operation == "export":
        fields["batch_id"] = ref("Identifier")
    required = list(fields)
    if expected:
        fields["expected"] = expected
        if expected.get("required"):
            required.append("expected")
    return obj(fields, *required)


def filters(shape, names, schema):
    branches = [obj({op: array(ref(schema), 32)}, op) for op in ("and", "or")]
    for name in sorted(names):
        definition = shape.fields[name]
        ops = ["eq"]
        if definition["type"] in {"integer", "decimal", "date", "datetime"}:
            ops.extend(["lt", "lte", "gt", "gte"])
        operand = field(definition, False)
        for operator, value in (({"enum": ops}, operand), ({"const": "in"}, array(operand, 200)),
                                ({"const": "isNull"}, {"type": "boolean"})):
            rule = {"field": {"const": name}, "op": operator, "value": value}
            required = ["field", "op"] if operator.get("const") == "isNull" else list(rule)
            branches.append(obj(rule, *required))
    return {"oneOf": branches}


def query(name, schema):
    return {"name": name, "in": "query", "content": {"application/json": {"schema": schema}}}


def expected_header(schema, required):
    content = {"type": "string", "contentEncoding": "base64url", "contentMediaType": "application/json",
               "contentSchema": schema}
    return {"name": "IXL-Expected", "in": "header", "required": required, "schema": content}
