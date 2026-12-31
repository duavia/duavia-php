import json
from datetime import datetime
from .db import Fault
from .identities import parse_field
from .mysql_catalog import rows, execute
from .shape import path, quote, require


def predicate(keys):
    require(keys, "missing-key")
    return " AND ".join(quote(k) + "=%s" for k in keys)


class Dml:
    def __init__(self, shape, keys):
        self.s = shape
        self.keys = keys
        self.db = keys.db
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
            result = rows(self.db, "SELECT 1 FROM " + quote(link.table) + " WHERE " + predicate(target) + " FOR SHARE",
                          *target.values())
            require(len(result) == 1, "reference-not-found")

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
                table, col = path(f["target"])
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
        fields = ",".join(quote(k) for k in values)
        args = ",".join(["%s"] * len(values))
        return execute(self.db, f"INSERT INTO {quote(table)} ({fields}) VALUES ({args})", *values.values())[1]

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
                count, _ = execute(self.db, "DELETE FROM " + quote(table) + " WHERE " + predicate(keys), *keys.values())
                if table == self.s.root and count != 1:
                    raise Fault(409, "record-missing")
        else:
            require(op == "update", "operation-denied")
            for table in [self.s.root, *self.owned]:
                changes = self.changes[table]
                if not changes:
                    continue
                keys = self.key_for(table)
                assignments = ",".join(quote(k) + "=%s" for k in changes)
                where = " WHERE " + predicate(keys)
                count, _ = execute(self.db, "UPDATE " + quote(table) + " SET " + assignments + where,
                                   *changes.values(), *keys.values())
                if not count and not rows(self.db, "SELECT 1 FROM " + quote(table) + where + " FOR UPDATE", *keys.values()):
                    raise Fault(409, "missing-owned-row")
        return local
