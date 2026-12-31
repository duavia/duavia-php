import json
from .access import evaluate
from .db import Fault
from .identities import parse_field
from .mysql_reads import Reads
from .source_projection import Projection, scalar, wire
from .shape import require


class SourceReads(Reads):
    def __init__(self, source, shape, keys):
        self.shape, self.keys, self.source = shape, keys, source
        self.projection = Projection(source, shape)
        self.owner_rule = None
        self.bindings, self.order = [], []
        self.base = self.projection.select + " WHERE "
        if self.projection.tenant:
            self.base += self.projection.tenant + "=" + self.bind(keys.scope)
        else:
            self.base += "1=1" if keys.scope == "default" else "1=0"

    def date_expression(self, term):
        if self.source.oracle:
            return f"TRUNC({term})"
        if self.source.sqlite:
            return f"SUBSTR({term},1,10)"
        if self.source.legacy:
            return f"LEFT({term},10)"
        return super().date_expression(term)

    def comparison(self, key):
        expression = self.sort_expression(key, self.projection.columns[key][0])
        if self.shape.fields[key]["type"] == "string" and "mapping" not in self.shape.fields[key]:
            if self.source.mysql:
                return "BINARY " + expression
            if self.source.mssql:
                return expression + " COLLATE Latin1_General_100_BIN2"
            if self.source.sqlite:
                return expression + " COLLATE BINARY"
        return expression

    def match(self, columns, local):
        components = json.loads(local)
        require(type(components) is list and len(components) == len(columns), "invalid-local-id")
        return "(" + " AND ".join(col + "=" + self.bind(v) for col, v in zip(columns, components)) + ")"

    def condition(self, expr, depth=0):
        if isinstance(expr, dict) and isinstance(expr.get("field"), str):
            field = self.shape.fields.get(expr["field"], {})
            if field.get("internal") is True:
                require(expr.get("op") == "eq" and self.owner_rule is None, "partner-owner")
                self.owner_rule = expr
            if "mapping" in field and expr.get("op") != "isNull":
                require(set(expr) == {"field", "op", "value"} and expr["op"] in ("eq", "in"), "invalid-comparison")
                values = expr["value"] if expr["op"] == "in" else [expr["value"]]
                require(type(values) is list and 1 <= len(values) <= 200, "invalid-membership")
                cols = self.projection.columns[field["key"]]
                return "(" + " OR ".join(self.match(cols, self.keys.local(field["mapping"], parse_field(field, v)))
                                          for v in values) + ")"
        return super().condition(expr, depth)

    def decode(self, row):
        scope, data = self.projection.decode(row)
        if scope != self.keys.scope or self.owner_rule is not None and not evaluate(self.owner_rule, data):
            raise Fault(404, "not-found")
        return data

    def one(self, local, filters=None, lock=False):
        sql = self.base + " AND " + self.match(self.projection.columns["id"], local) + " AND " + self.condition(filters)
        if lock:
            if self.source.mysql:
                sql += " FOR UPDATE"
            elif self.source.pg:
                sql += " FOR UPDATE OF t0"
            elif self.source.oracle:
                sql += " FOR UPDATE OF " + self.projection.columns["id"][0]
        rows = self.source.query(sql, *self.bindings)
        if len(rows) != 1:
            raise Fault(404, "not-found")
        record = self.decode(rows[0])
        if record["id"] != local:
            raise Fault(404, "not-found")
        return record

    def page(self, op, fields, filters, sort, after, limit, export):
        query = self.base + " AND " + self.condition(filters)
        columns = []
        for key, desc in (*self.sort_fields(op, fields, sort, limit, export), ("id", False)):
            for term in self.projection.columns[key]:
                columns.append((self.shape.fields[key], self.projection.alias[term]))
                self.order.append((self.sort_expression(key, term), desc))
        if after:
            require(type(after) is list and len(after) == len(self.order), "invalid-cursor")
            cursor = [parse_field(field, v) if v is not None and field["type"] == "date" else v
                      for (field, _), v in zip(columns, after)]
            query += " AND " + self.seek(cursor)
        order = []
        for term, desc in self.order:
            direction = " DESC" if desc else " ASC"
            nulls = (" NULLS LAST" if desc else " NULLS FIRST") if self.source.pg or self.source.oracle else ""
            order.append(term + direction + nulls)
        query += " ORDER BY " + ",".join(order)
        if self.source.mssql or self.source.oracle:
            query += f" OFFSET 0 ROWS FETCH NEXT {limit + 1} ROWS ONLY"
        else:
            query += f" LIMIT {limit + 1}"
        rows = self.source.query(query, *self.bindings)
        items, cursor = [], None
        for row in rows[:limit]:
            item = self.decode(row)
            key = item["id"]
            items.append(dict(item, _key=key) if export else self.keys.project(self.shape, key, item, fields))
        if len(rows) > limit:
            last = rows[limit - 1]
            cursor = [wire(field, last[alias]) if field["type"] == "date" else
                      scalar(last[alias]) if last[alias] is not None else None for field, alias in columns]
        return dict(items=items, next=cursor)
