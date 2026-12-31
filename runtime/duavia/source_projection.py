import json
from datetime import datetime, timezone
from decimal import Decimal
from .shape import require


def scalar(value):
    if isinstance(value, bytes):
        return value.decode("utf8")
    return str(value)


def identity(values):
    if any(v is None for v in values):
        return None
    return json.dumps([scalar(v) for v in values], ensure_ascii=False)


def wire(f, value):
    if value is None:
        return None
    kind = f["type"]
    if kind == "decimal":
        number = Decimal(str(value))
        return format(number, f'.{f["scale"]}f' if f.get("scale") is not None else "f")
    if kind == "date":
        return str(value)[:10]
    if kind == "datetime":
        dt = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
        if dt.tzinfo:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt.isoformat(timespec="microseconds") + "Z"
    if kind == "integer":
        return int(value)
    if kind == "boolean":
        return bool(int.from_bytes(value) if isinstance(value, bytes) else int(value))
    return scalar(value)


class Projection:
    def __init__(self, source, shape):
        self.db, self.s = source, shape
        self.aliases = {t: "t" + str(i) for i, t in enumerate(shape.tables)}
        self.base = " FROM " + source.quote(shape.root) + " t0"
        for link in shape.links.values():
            join = " LEFT JOIN " if link.optional else " JOIN "
            self.base += join + source.quote(link.table) + " " + self.aliases[link.table] + " ON "
            self.base += " AND ".join(self.col(link.parent, a) + "=" + self.col(link.table, b)
                                      for a, b in zip(link.left, link.right))
        self.tenant = self.col(shape.root, shape.tenant) if shape.tenant else None
        self.columns = {k: self.expressions(f) for k, f in shape.fields.items()}
        selected = ([self.tenant] if self.tenant else []) + [x for group in self.columns.values() for x in group]
        self.alias = {expr: "c" + str(i) for i, expr in enumerate(dict.fromkeys(selected))}
        self.select = "SELECT " + ",".join(expr + " AS " + key for expr, key in self.alias.items()) + self.base

    def col(self, table, column):
        return self.aliases[table] + "." + self.db.quote(column)

    def expressions(self, field):
        if field["key"] == "id":
            return [self.col(self.s.root, k) for k in self.s.identity]
        if "mapping" in field:
            link = self.s.reference(field)
            return [self.col(link.table, k) for k in link.right if k != self.s.tenants[link.table]]
        if "calc" not in field:
            return [self.col(*self.s.binding(field))]
        calc = field["calc"]
        terms = [self.col(*pair) for pair in self.s.binding(field, "args")]
        default = {"empty": "''", "zero": "0"}.get(calc["nulls"])
        if default:
            terms = [f"COALESCE({v},{default})" for v in terms]
        if calc["op"] == "concat":
            if self.db.mysql:
                return ["CONCAT(" + ",".join(terms) + ")"]
            expr = ("+" if self.db.mssql else "||").join(terms)
            if self.db.oracle and not default:
                missing = " OR ".join(x + " IS NULL" for x in terms)
                expr = f"CASE WHEN {missing} THEN NULL ELSE {expr} END"
        else:
            expr = {"add": "+", "subtract": "-", "multiply": "*"}[calc["op"]].join(terms)
        return ["(" + expr + ")"]

    def decode(self, row):
        fields = {}
        for key, expressions in self.columns.items():
            f = self.s.fields[key]
            values = [row[self.alias[x]] for x in expressions]
            fields[key] = identity(values) if "mapping" in f else wire(f, values[0])
        scope = scalar(row[self.alias[self.tenant]]) if self.tenant else "default"
        require(fields["id"] and len(fields["id"].encode()) <= 1024 and 0 < len(scope) <= 96, "source-key")
        return scope, fields

    def records(self, lock=False):
        for row in self.db.stream(self.select + (" LOCK IN SHARE MODE" if lock else "")):
            yield self.decode(row)
