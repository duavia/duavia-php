import re
from .db import Fault


def require(valid, code):
    if not valid:
        raise Fault(422, code)


def name(value):
    require(isinstance(value, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,63}", value), "invalid-name")
    return value


def names(values):
    require(isinstance(values, list), "invalid-list")
    return [name(v) for v in values]


def expected_fields(rule):
    return {field for key in ("expected", "expectedOnChange") for field in names(rule.get(key, []))}


def quote(value):
    return chr(96) + name(value) + chr(96)


def source_name(table):
    require(not name(table).lower().startswith("ixl_"), "reserved-table")
    return table


def path(source):
    require(isinstance(source, str) and source.count(".") == 1, "invalid-source")
    return names(source.split("."))


class Link:
    def __init__(self, spec):
        self.spec = spec
        self.key = name(spec.get("key"))
        self.table = source_name(spec.get("table"))
        self.target = name(spec["object"]) if spec.get("object") else ""
        self.optional = spec.get("optional") is True
        self.owned = spec.get("owned") is True
        self.left, self.right = [], []
        self.parent = None
        for pair in spec.get("on", []):
            require(isinstance(pair, list) and len(pair) == 2, "invalid-join")
            parent, a = path(pair[0])
            table, b = path(pair[1])
            self.parent = self.parent or parent
            require(parent == self.parent and table == self.table and a not in self.left and b not in self.right,
                    "ambiguous-" + self.key)
            self.left.append(a)
            self.right.append(b)
        require(self.parent, "empty-join")


class Shape:
    def __init__(self, definition):
        self.definition = definition
        self.key = name(definition.get("key"))
        require(self.key == self.key.lower() and len(self.key) <= 38, "object-key")
        self.root = source_name(definition.get("root"))
        identity = definition.get("identity", {})
        self.tenant = (identity.get("tenant") or {}).get("column")
        if self.tenant:
            name(self.tenant)
        self.local_key = names(identity.get("localKey"))
        self.identity = [k for k in self.local_key if k != self.tenant]
        require(self.identity and len(set(self.local_key)) == len(self.local_key), "invalid-identity")
        self.fields = {name(f.get("key")): f for f in definition.get("fields", [])}
        require(len({k.lower() for k in self.fields}) == len(definition.get("fields", [])), "duplicate-field")
        require(self.fields.get("id", {}).get("mapping") == self.key, "public-identity")
        self.execution = definition.get("execution", {}).get("fields", {})
        self.links = {}
        pending = [Link(r) for r in definition.get("relations", [])]
        self.tenants = {self.root: self.tenant}
        while pending:
            link = next((r for r in pending if r.parent in self.tenants), None)
            require(link, "cyclic-or-missing-relation")
            require(link.table not in self.tenants, "ambiguous-" + link.table)
            if self.tenant:
                require(self.tenants[link.parent] in link.left, "missing-tenant-" + link.key)
                self.tenants[link.table] = link.right[link.left.index(self.tenants[link.parent])]
            else:
                self.tenants[link.table] = None
            self.links[link.table] = link
            pending.remove(link)
        self.tables = list(self.tenants)
        self.operations = definition.get("operations", {})
        self.preconditions = sorted({f for op in ("update", "delete") for f in expected_fields(self.operations.get(op, {}))})
        require(set(self.preconditions) <= self.fields.keys(), "unknown-precondition")

    def binding(self, f, mode="read"):
        if self.execution:
            return self.execution[f["key"]][mode]
        if mode == "args":
            return [path(arg) for arg in f["calc"]["args"]]
        return path(f["target" if mode == "write" else "source"])

    def reference(self, f):
        table, col = self.binding(f)
        choices = [r for r in self.links.values()
                   if r.parent == table and col in r.left and r.target == f.get("mapping")]
        require(len(choices) == 1 and not choices[0].owned, "ambiguous-reference-" + f["key"])
        return choices[0]
