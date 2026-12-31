import re
from decimal import Decimal
from functools import lru_cache

import simplejson
from jsonschema import Draft7Validator
from jsonschema.exceptions import SchemaError, ValidationError
from jsonschema.validators import validator_for
from referencing import Registry
from referencing.exceptions import Unresolvable

from .db import Fault
from .profile_insurance import INSURANCE
from .shape import require

BASE = dict(label="ACORD NGDS · JSON Schema", media="application/json", fields=(), required=())
ERROR = "invalid-ngds-schema"
FORMATS = frozenset(("ngds", *INSURANCE))


def read(text):
    from .formats import unique
    return simplejson.loads(text, use_decimal=True, object_pairs_hook=unique, allow_nan=False)


def check_refs(node, depth=0):
    require(depth <= 64, ERROR)
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("$ref", "$recursiveRef", "$dynamicRef"):
                require(isinstance(value, str) and value.startswith("#/"), ERROR)
            check_refs(value, depth + 1)
    elif isinstance(node, list):
        for item in node:
            check_refs(item, depth + 1)


def columns(schema):
    from .rest_mapping import EXTERNAL
    kinds, required = {}, set()

    def visit(node, path, mandatory):
        require(isinstance(node, dict) and len(path) <= 16 and len(".".join(path)) <= 512, ERROR)
        if "$ref" in node:
            item = schema
            for name in node["$ref"][2:].split("/"):
                item = item[name.replace("~1", "/").replace("~0", "~")]
            visit(item, path, mandatory)
        elif node.get("properties") or node.get("allOf"):
            for part in node.get("allOf", []):
                visit(part, path, mandatory)
            for key, child in node.get("properties", {}).items():
                require(EXTERNAL.fullmatch(key), ERROR)
                visit(child, path + [key], mandatory and key in node.get("required", []))
        else:
            require(path and len(kinds) < 4096, ERROR)
            key = ".".join(path)
            kind = node.get("type")
            if isinstance(kind, list):
                kind = next((t for t in kind if t != "null"), None)
            kinds[key] = kind
            if mandatory:
                required.add(key)

    visit(schema, [], True)
    require(kinds, ERROR)
    return kinds, sorted(required)


@lru_cache(maxsize=16)
def compile_schema(text):
    try:
        schema = read(text)
        require(isinstance(schema, dict), ERROR)
        check_refs(schema)
        cls = validator_for(schema, default=None) if "$schema" in schema else Draft7Validator
        require(cls is not None, ERROR)
        cls.check_schema(schema)
        kinds, required = columns(schema)
        validator = cls(schema, registry=Registry(), format_checker=cls.FORMAT_CHECKER)
        return validator, kinds, required
    except (ValueError, KeyError, TypeError, RecursionError, SchemaError, ArithmeticError, re.error) as exc:
        raise Fault(422, ERROR) from exc


def descriptor(compiled):
    validator, kinds, required = compiled
    title = validator.schema.get("title")
    label = "ACORD NGDS · " + title[:96] if title else BASE["label"]
    return dict(BASE, label=label, fields=tuple(kinds), required=required)


def describe(text):
    require(isinstance(text, str) and len(text.encode("utf-8")) <= 524288, ERROR)
    return descriptor(compile_schema(text))


@lru_cache(maxsize=len(INSURANCE))
def bundled(fmt):
    name, schema = INSURANCE[fmt]
    compiled = compile_schema(simplejson.dumps(schema))
    info = descriptor(compiled)
    info["label"] = f"Duavia · {name} · JSON"
    return info, compiled


def compiled_mapping(mapping):
    if mapping["format"] == "ngds":
        return compile_schema(mapping["schema"])
    return bundled(mapping["format"])[1]


def validate(validator, value):
    try:
        validator.validate(value)
    except (ValidationError, Unresolvable, re.error, ArithmeticError, RecursionError) as exc:
        raise Fault(422, "invalid-ngds-document") from exc


def encode(mapping, data):
    validator, kinds, _ = compiled_mapping(mapping)
    for field, parts in mapping["compiled"]["segments"].items():
        path = mapping["fields"][field]
        node = data
        for part in parts[:-1]:
            node = node[part]
        key, kind = parts[-1], kinds[path]
        if isinstance(node[key], str) and kind in ("array", "object", "number", "integer"):
            node[key] = read(node[key])
    validate(validator, data)
    return simplejson.dumps(data, use_decimal=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def decode(mapping, raw):
    validator, _, _ = compiled_mapping(mapping)
    data = read(raw.decode("utf-8"))
    require(isinstance(data, dict), "invalid-ngds-document")
    validate(validator, data)
    result = {}
    for field, parts in mapping["compiled"]["segments"].items():
        node = data
        for part in parts:
            if not isinstance(node, dict) or part not in node:
                break
            node = node[part]
        else:
            if isinstance(node, (list, dict)):
                node = simplejson.dumps(node, use_decimal=True, ensure_ascii=False, separators=(",", ":"))
            elif isinstance(node, Decimal):
                require(abs(node.adjusted()) <= 1024, "invalid-ngds-document")
                node = format(node, "f")
            result[mapping["fields"][field]] = node
    return result
