import json
from datetime import date, datetime
from .db import Fault
from .identities import parse_field
from .mysql_catalog import rows, execute
from .shape import quote, require


def predicate(keys, identifier):
    require(keys, "missing-key")
    return " AND ".join(identifier(k) + "=%s" for k in keys)


class Dml:
    def __init__(self, shape, keys, source=None):
        self.s = shape
        self.keys = keys
        self.db = keys.db
        self.source = source
        self.quote = source.quote if source else quote
        self.identity = {shape.tenant: keys.scope} if shape.tenant else {}
        self.changes = {t: {} for t in shape.tables}
        self.owned = [link.table for link in shape.links.values() if link.owned]

    def reference(self, link, local):
        target = {}
        tenant = self.s.tenants[link.table]
        cols = json.loads(local) if local is not None else []
        count = len(link.right) - int(bool(tenant))
        require(local is None or len(cols) == count, "reference-key")
        if local is None:
            cols = [None] * count
        values = iter(cols)
        for left, right in zip(link.left, link.right):
            if right == tenant:
                target[right] = self.keys.scope
            else:
                target[right] = next(values)
                self.changes[link.parent][left] = target[right]
        if local is not None:
            result = self.lookup(link.table, target, True)
            require(len(result) == 1, "reference-not-found")

    def lookup(self, table, keys, share=False):
        sql = "SELECT 1 FROM " + self.quote(table) + " WHERE " + predicate(keys, self.quote)
        if self.source:
            return self.source.query(sql + (" FOR UPDATE" if self.source.mysql else ""), *keys.values())
        return rows(self.db, sql + (" FOR SHARE" if share else " FOR UPDATE"), *keys.values())

    def change(self, sql, *params):
        if self.source:
            return self.source.change(sql, *params)
        return execute(self.db, sql, *params)[0]

    def normalize(self, data, write=False):
        result = data.copy()
        for key in sorted(data):
            f = self.s.fields[key]
            value = parse_field(f, data[key])
            if "mapping" in f:
                local = self.keys.local(f["mapping"], value) if value is not None else None
                result[key] = local
                if write:
                    self.reference(self.s.reference(f), local)
            elif write:
                table, col = self.s.binding(f, "write")
                self.changes[table][col] = value
            if isinstance(value, datetime):
                result[key] = value.isoformat(timespec="microseconds") + "Z"
        return result

    def key_for(self, table):
        if table == self.s.root:
            return self.identity
        link = self.s.links[table]
        return {target: self.identity[source] for source, target in zip(link.left, link.right)}

    def insert(self, table):
        values = self.changes[table] | self.key_for(table)
        if self.source:
            return self.source.insert(table, values, self.s.identity[0] if table == self.s.root else None)
        fields = ",".join(quote(k) for k in values)
        args = ",".join(["%s"] * len(values))
        return execute(self.db, f"INSERT INTO {quote(table)} ({fields}) VALUES ({args})", *values.values())[1]

    def assignment(self, key, value):
        column = self.quote(key)
        if type(value) is not date:
            return f"{column}=%s"
        if not self.source or self.source.mysql:
            expr = f"CONCAT(%s,COALESCE(SUBSTR({column},11),''))"
        elif self.source.sqlite:
            expr = f"%s || COALESCE(SUBSTR({column},11),'')"
        elif self.source.pg:
            expr = f"CAST(%s AS date) + COALESCE(CAST(CAST({column} AS timestamp) AS time),TIME '00:00:00')"
        elif self.source.mssql:
            current = f"ISNULL({column},'19000101')"
            expr = f"DATEADD(day,DATEDIFF(day,CAST({current} AS date),CAST(%s AS date)),{current})"
        else:
            expr = (f"CAST(%s AS TIMESTAMP(9)) + COALESCE(CAST({column} AS TIMESTAMP(9))"
                    f" - CAST(TRUNC({column}) AS TIMESTAMP(9)),INTERVAL '0' SECOND)")
        return f"{column}={expr}"

    def apply(self, op, local):
        if op == "create":
            identity = str(self.insert(self.s.root))
            self.identity[self.s.identity[0]] = identity
            for table in self.owned:
                self.insert(table)
            return json.dumps([identity])
        values = json.loads(local)
        require(len(values) == len(self.s.identity), "invalid-local-id")
        self.identity.update(zip(self.s.identity, values))
        if op == "delete":
            for table in [*reversed(self.owned), self.s.root]:
                keys = self.key_for(table)
                count = self.change("DELETE FROM " + self.quote(table) + " WHERE " + predicate(keys, self.quote), *keys.values())
                if table == self.s.root and count != 1:
                    raise Fault(409, "record-missing")
        else:
            require(op == "update", "operation-denied")
            for table in [self.s.root, *self.owned]:
                changes = self.changes[table]
                if not changes:
                    continue
                keys = self.key_for(table)
                assignments = ",".join(self.assignment(k, v) for k, v in changes.items())
                where = " WHERE " + predicate(keys, self.quote)
                count = self.change("UPDATE " + self.quote(table) + " SET " + assignments + where,
                                    *changes.values(), *keys.values())
                if not count and not self.lookup(table, keys):
                    raise Fault(409, "missing-owned-row")
        return local
