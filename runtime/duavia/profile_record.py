import json
import re
from datetime import date, datetime
from urllib.parse import urlsplit

from .shape import require

LIMIT = 1048576
OFFSET = r"[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00)"


def day(value):
    require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value), "profile-date")
    return date.fromisoformat(value)


def instant(value):
    pattern = rf"[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}T[0-9]{{2}}:[0-9]{{2}}:[0-9]{{2}}(?:\.[0-9]+)?(?:Z|{OFFSET})"
    require(re.fullmatch(pattern, value), "profile-date")
    return datetime.fromisoformat(value)


def uri(value):
    require(re.fullmatch(r"[a-zA-Z][a-zA-Z0-9+.-]*:[A-Za-z0-9_.!~*'();,:@&=+$%/?#\[\]-]+", value)
            and not re.search(r"%(?![0-9a-fA-F]{2})", value), "profile-uri")
    parsed = urlsplit(value)
    if parsed.scheme in ("http", "https"):
        require(parsed.hostname and parsed.username is None and parsed.port != 0, "profile-uri")


def _names(schema):
    if isinstance(schema, str):
        yield schema
    elif isinstance(schema, dict):
        for part in schema.values():
            yield from _names(part)
    elif isinstance(schema, list):
        yield from _names(schema[0])


def _encode(schema, data):
    if isinstance(schema, str):
        return data.get(schema)
    if isinstance(schema, list):
        item = _encode(schema[0], data)
        return [item] if item is not None else None
    result = {}
    for key, part in schema.items():
        if isinstance(part, tuple):
            continue
        value = _encode(part, data)
        if value is not None:
            result[key] = value
    if not result:
        return None
    for key, part in reversed(schema.items()):
        if isinstance(part, tuple):
            result = {key: part[0], **result}
    return result


def _decode(schema, node, data):
    if isinstance(schema, str):
        require(type(node) in (str, bool), "profile-field")
        data[schema] = node
    elif isinstance(schema, list):
        require(isinstance(node, list) and len(node) == 1, "profile-cardinality")
        _decode(schema[0], node[0], data)
    else:
        require(isinstance(node, dict) and node.keys() <= schema.keys(), "profile-fields")
        size = len(data)
        for key, part in schema.items():
            if isinstance(part, tuple):
                require(key in node and node[key] in part, "profile-constant")
            elif key in node:
                _decode(part, node[key], data)
        require(len(data) > size, "profile-required")


def profile(label, schema, required, check, media="application/json", accepts=(), booleans=()):
    fields = tuple(_names(schema))

    def validate(values, inbound):
        require(values and set(required) <= values.keys(), "profile-required")
        for key, value in values.items():
            if key in booleans:
                require(type(value) is bool, "profile-boolean")
            else:
                require(isinstance(value, str) and value.strip() and
                        not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", value), "profile-field")
        check(values, inbound)

    def encode(data):
        require(type(data) is dict and data.keys() <= set(fields), "profile-fields")
        values = {k: v for k, v in data.items() if v is not None}
        validate(values, False)
        result = json.dumps(_encode(schema, values), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        raw = result.encode("utf-8")
        require(len(raw) <= LIMIT, "profile-size")
        return raw

    def decode(raw):
        from .formats import unique
        require(isinstance(raw, bytes) and 0 < len(raw) <= LIMIT, "profile-size")
        try:
            body = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
        except (ValueError, RecursionError) as error:
            raise ValueError("invalid-profile-json") from error
        data = {}
        _decode(schema, body, data)
        validate(data, True)
        return data

    return dict(label=label, media=media, fields=fields, required=tuple(required), model=schema, booleans=booleans,
                accepts=tuple(accepts), encode=encode, decode=decode)
