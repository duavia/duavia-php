import json
from .db import Fault
from .identities import as_str, parse_field
from .mysql_catalog import rows
from .shape import quote, require


class Reads:
    def __init__(self, shape, keys):
        self.shape, self.keys = shape, keys
        self.bindings = [keys.scope]
        self.base = " FROM " + quote("ixl_src_" + shape.key) + " WHERE _scope=%s"
        self.order = []

    def bind(self, value):
        self.bindings.append(value)
        return "%s"

    def operand(self, field, value):
        parsed = parse_field(field, value)
        require(parsed is not None, "missing-filter-value")
        if "mapping" in field:
            parsed = self.keys.local(field["mapping"], parsed)
        return self.bind(parsed)

    def date_expression(self, term):
        return f"CAST({term} AS DATE)"

    def sort_expression(self, key, term):
        return self.date_expression(term) if self.shape.fields[key]["type"] == "date" else term

    def comparison(self, key):
        column = self.sort_expression(key, quote(key))
        return f"CAST({column} AS BINARY)" if self.shape.fields[key]["type"] == "string" else column

    def condition(self, expr, depth=0):
        if not expr and not depth:
            return "1=1"
        require(depth <= 10 and isinstance(expr, dict) and expr, "invalid-filter")
        for group in ("and", "or"):
            if group in expr:
                children = expr[group]
                require(len(expr) == 1 and isinstance(children, list) and 1 <= len(children) <= 100, "invalid-filter-group")
                join = " AND " if group == "and" else " OR "
                return "(" + join.join(self.condition(child, depth + 1) for child in children) + ")"
        key, op, value = expr.get("field"), expr.get("op"), expr.get("value")
        require(set(expr) <= {"field", "op", "value"} and key in self.shape.fields, "unknown-filter")
        column, field = self.comparison(key), self.shape.fields[key]
        if op == "isNull":
            require(type(expr.get("value", True)) is bool, "null-filter")
            return column + (" IS NOT NULL" if value is False else " IS NULL")
        if op == "in":
            require(isinstance(value, list) and 1 <= len(value) <= 200, "invalid-membership")
            return column + " IN (" + ",".join(self.operand(field, v) for v in value) + ")"
        operators = {"eq": "=", "lt": "<", "lte": "<=", "gt": ">", "gte": ">="}
        require(op in operators and (op == "eq" or field["type"] in ("integer", "decimal", "date", "datetime")),
                "invalid-comparison")
        return column + operators[op] + self.operand(field, value)

    def seek(self, cursor, index=0):
        column, desc = self.order[index]
        value = cursor[index]
        if value is None:
            clause = "1=0" if desc else column + " IS NOT NULL"
        elif desc:
            clause = f"({column}<{self.bind(value)} OR {column} IS NULL)"
        else:
            clause = column + ">" + self.bind(value)
        if index == len(self.order) - 1:
            return clause
        same = column + (" IS NULL" if value is None else "=" + self.bind(value))
        return "(" + clause + " OR (" + same + " AND " + self.seek(cursor, index + 1) + "))"

    def sort_fields(self, op, fields, sort, limit, export):
        require(type(limit) is int and 0 < limit <= (500 if export else 200), "invalid-limit")
        sort = sort or []
        require(type(sort) is list and len(sort) <= 8, "invalid-sort")
        approved = self.shape.operations[op].get("sort", [])
        for rule in sort:
            key = rule.get("field")
            require(key in fields and key in approved and type(rule.get("desc", False)) is bool, "sort-denied")
            yield key, rule.get("desc", False)

    def page(self, op, fields, filters, sort, after, limit, export):
        for key, desc in self.sort_fields(op, fields, sort, limit, export):
            self.order.append((self.sort_expression(key, quote(key)), desc))
        self.order.append(("_key", False))
        columns = [f"{col} AS _s{i}" for i, (col, _) in enumerate(self.order)]
        order = [col + (" DESC" if desc else " ASC") for col, desc in self.order]
        sql = "SELECT _data," + ",".join(columns) + self.base + " AND " + self.condition(filters)
        if after:
            require(type(after) is list and len(after) == len(self.order), "invalid-cursor")
            sql += " AND " + self.seek(after)
        sql += " ORDER BY " + ",".join(order) + " LIMIT " + self.bind(limit + 1)
        result = rows(self.keys.db, sql + (" FOR SHARE" if export else ""), *self.bindings)
        items, cursor = [], None
        for row in result[:limit]:
            raw = json.loads(row["_data"])
            local = as_str(row["_s" + str(len(columns) - 1)])
            items.append(dict(raw, _key=local) if export else self.keys.project(self.shape, local, raw, fields))
        if len(result) > limit:
            last = result[limit-1]
            values = [as_str(last["_s" + str(i)]) for i in range(len(columns))]
            cursor = [str(v) if v is not None else None for v in values]
        return {"items": items, "next": cursor}

    def one(self, local, filters=None, lock=False):
        sql = "SELECT _data" + self.base + " AND _key=" + self.bind(local) + " AND " + self.condition(filters)
        result = rows(self.keys.db, sql + (" FOR UPDATE" if lock else ""), *self.bindings)
        if not result:
            raise Fault(404, "not-found")
        return json.loads(result[0]["_data"])
