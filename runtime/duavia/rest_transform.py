import ast
import operator
import re
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP, localcontext
from functools import lru_cache

from . import masking
from .db import Fault
from .shape import require

DATES = {"YYYY-MM-DD": "%Y-%m-%d", "DD.MM.YYYY": "%d.%m.%Y", "DD/MM/YYYY": "%d/%m/%Y", "YYYYMMDD": "%Y%m%d"}
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
RULES = {"formula": {"expr"}, "concat": {"field", "separator"}, "currency": {"from", "to", "rate", "scale"},
         "if": {"equals", "yes", "no"}, "date": {"format"}, "split": {"separator"}, "join": {"separator"},
         "mask": {"keep"}, "redact": set()}
ERROR = "invalid-transform"


def number(value):
    require(type(value) in (str, int, float) and re.fullmatch(r"-?[0-9]{1,65}(?:\.[0-9]{1,65})?", str(value)), ERROR)
    return Decimal(str(value))


@lru_cache(maxsize=256)
def formula(expr):
    require(0 < len(expr) <= 256 and re.fullmatch(r"[a-zA-Z0-9_(). +*/-]+", expr), ERROR)
    try:
        tree = ast.parse(expr.strip(), mode="eval").body
    except (SyntaxError, ValueError):
        raise Fault(422, ERROR) from None
    names = set()

    def parse(node, depth=0):
        require(depth <= 12, ERROR)
        if isinstance(node, ast.Name):
            names.add(node.id)
            return node.id
        if isinstance(node, ast.Constant):
            return number(ast.get_source_segment(expr.strip(), node))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return operator.sub, Decimal(0), parse(node.operand, depth + 1)
        require(isinstance(node, ast.BinOp) and type(node.op) in OPS, ERROR)
        return OPS[type(node.op)], parse(node.left, depth + 1), parse(node.right, depth + 1)

    return parse(tree), names


def calculate(node, data):
    if isinstance(node, Decimal):
        return node
    if isinstance(node, str):
        return number(data[node])
    func, left, right = node
    return func(calculate(left, data), calculate(right, data))


def masks(mapping):
    return {k: spec for k, spec in mapping.get("transforms", {}).items() if spec["op"] in ("mask", "redact")}


def validate(mapping):
    rules = mapping.get("transforms", {})
    require(type(mapping.get("fields")) is dict and mapping.get("direction") in ("inbound", "outbound"), ERROR)
    fields = mapping["fields"].keys() - {"id"}
    outbound = mapping["direction"] == "outbound"
    require(mapping["format"] == "json" and type(rules) is dict and rules.keys() <= fields, ERROR)
    for key, spec in rules.items():
        require(type(spec) is dict and type(spec.get("op")) is str and spec["op"] in RULES, ERROR)
        op = spec["op"]
        require(spec.keys() == RULES[op] | {"op"}, ERROR)
        require(all(type(spec[k]) is str and len(spec[k]) <= 256 for k in RULES[op] - {"keep", "scale"}), ERROR)
        if op == "formula":
            require(formula(spec["expr"])[1] <= fields, ERROR)
        if op == "concat":
            require(spec["field"] in fields, ERROR)
        if op == "currency":
            require(all(re.fullmatch("[A-Z]{3}", spec[c]) for c in ("from", "to"))
                    and spec["from"] != spec["to"] and number(spec["rate"]) > 0
                    and type(spec["scale"]) is int and 0 <= spec["scale"] <= 12, ERROR)
        if op == "date":
            require(spec["format"] in DATES, ERROR)
        if op in ("split", "join"):
            require(outbound == (op == "split") and 0 < len(spec["separator"]) <= 16, ERROR)
    masking.validate(masks(mapping), fields if outbound else set())


def text(value):
    require(type(value) in (str, int, bool, float, Decimal), ERROR)
    return str(value).lower() if type(value) is bool else str(value)


def convert(rule, value, data, inbound):
    op = rule["op"]
    if op == "formula":
        return calculate(formula(rule["expr"])[0], data)
    if op == "currency":
        return (number(value) * number(rule["rate"])).quantize(Decimal(1).scaleb(-rule["scale"]), rounding=ROUND_HALF_UP)
    if op == "concat":
        return text(value) + rule["separator"] + text(data[rule["field"]])
    if op == "if":
        return rule["yes"] if text(value) == rule["equals"] else rule["no"]
    if op == "date":
        fmt = DATES[rule["format"]]
        if inbound:
            return datetime.strptime(value, fmt).date().isoformat()
        return datetime.fromisoformat(value).strftime(fmt)
    if op == "split":
        require(isinstance(value, str) and value.count(rule["separator"]) < 4096, ERROR)
        return value.split(rule["separator"])
    require(type(value) is list and len(value) <= 4096, ERROR)
    return rule["separator"].join(text(v) for v in value)


def apply(mapping, data, definition=None):
    if not mapping.get("transforms"):
        return data
    protected = masks(mapping)
    values = masking.apply(protected, data)
    result = values.copy()
    inbound = mapping["direction"] == "inbound"
    fields = {f["key"]: f for f in definition["fields"]} if inbound else {}
    try:
        with localcontext() as context:
            context.prec = 130
            for name, spec in mapping["transforms"].items():
                if values.get(name) is None or name in protected:
                    continue
                value = convert(spec, values[name], values, inbound)
                target = fields.get(name, {})
                if target.get("type") == "integer":
                    value = Decimal(value)
                    require(value.is_finite() and abs(value) < 2**64 and value == value.to_integral_value(), ERROR)
                    value = int(value)
                elif target.get("type") == "boolean":
                    require(value in ("true", "false"), ERROR)
                    value = value == "true"
                elif isinstance(value, Decimal):
                    require(value.is_finite() and -130 <= value.adjusted() <= 130, ERROR)
                    scale = target.get("scale")
                    if scale is not None and spec["op"] == "formula":
                        value = value.quantize(Decimal(1).scaleb(-scale), rounding=ROUND_HALF_UP)
                    value = format(value, "f")
                result[name] = value
        return result
    except (TypeError, ValueError, ArithmeticError, KeyError) as error:
        raise Fault(422, ERROR) from error
