from .shape import quote


def as_text(expr):
    return f"CAST({expr} AS CHAR CHARACTER SET utf8mb4)"


def wire(field, expr, version):
    if field.get("mapping"):
        return expr
    kind = field["type"]
    if kind == "decimal":
        return as_text(expr)
    if kind == "date":
        return f"DATE_FORMAT({expr},'%Y-%m-%d')"
    if kind == "datetime":
        if field.get("instant"):
            expr = (f"CAST({expr} AT TIME ZONE '+00:00' AS DATETIME(6))" if version >= 80022
                    else f"TIMESTAMPADD(MICROSECOND,UNIX_TIMESTAMP({expr})*1000000,'1970-01-01 00:00:00')")
        return f"DATE_FORMAT({expr},'%Y-%m-%dT%H:%i:%s.%fZ')"
    if kind == "boolean":
        return f"CAST(IF({expr} IS NULL,NULL,IF({expr}=0,'false','true')) AS JSON)"
    return expr


class Projection:
    def __init__(self, s, changing=None, image=None, present=True, prefix="v", version=80400):
        self.s = s
        self.version = version
        self.changing = changing
        self.present = present
        self.aliases = {s.root: image if s.root == changing else "r"}
        self.joins = ""
        self.match = None
        for link in s.links.values():
            affected = link.table == changing
            alias = image if affected else prefix + str(len(self.aliases))
            self.aliases[link.table] = alias
            on = " AND ".join(self.col(link.parent, left) + "=" + alias + "." + quote(right)
                              for left, right in zip(link.left, link.right))
            if affected:
                self.match = "(" + on + ")" if present else "FALSE"
            else:
                join = "LEFT JOIN" if link.optional or changing else "JOIN"
                self.joins += f" {join} {quote(link.table)} {alias} ON {on}"
        self.scope = as_text(self.col(s.root, s.tenant)) if s.tenant else "_utf8mb4'default'"
        self.identity = self.local(s.root, s.identity)

    def col(self, table, column):
        if table == self.changing and not self.present:
            return "NULL"
        value = self.aliases[table] + "." + quote(column)
        return f"IF({self.match},{value},NULL)" if table == self.changing and self.match else value

    def local(self, table, columns):
        terms = ",".join(as_text(self.col(table, k)) for k in columns)
        return as_text("JSON_ARRAY(" + terms + ")")

    def expression(self, f):
        if f["key"] == "id":
            return self.identity
        if "mapping" in f:
            link = self.s.reference(f)
            cols = [k for k in link.right if k != self.s.tenants[link.table]]
            return f"IF({self.col(link.table, cols[0])} IS NULL,NULL,{self.local(link.table, cols)})"
        if "calc" not in f:
            return self.col(*self.s.binding(f))
        calc = f["calc"]
        terms = [self.col(*pair) for pair in self.s.binding(f, "args")]
        default = {"empty": "''", "zero": "0"}.get(calc["nulls"])
        if default:
            terms = [f"COALESCE({term},{default})" for term in terms]
        if calc["op"] == "concat":
            return "CONCAT(" + ",".join(terms) + ")"
        op = {"add": "+", "subtract": "-", "multiply": "*"}[calc["op"]]
        return "(" + op.join(terms) + ")"

    def data(self, fields=None):
        values = []
        for key in fields if fields is not None else self.s.fields:
            f = self.s.fields[key]
            values.append(f"'{key}'," + wire(f, self.expression(f), self.version))
        return "JSON_OBJECT(" + ",".join(values) + ")"

    def view(self):
        cols = [f"{self.scope} COLLATE utf8mb4_0900_bin AS _scope",
                f"CAST({self.identity} AS BINARY) AS _key", self.data() + " AS _data"]
        cols.extend(self.expression(f) + " AS " + quote(key) for key, f in self.s.fields.items())
        return ("CREATE OR REPLACE SQL SECURITY INVOKER VIEW " + quote("ixl_src_" + self.s.key)
                + " AS SELECT " + ",".join(cols) + " FROM " + quote(self.s.root) + " r" + self.joins)


def capture(s, table, event, version):
    direct = table == s.root
    insert, delete = event == "INSERT", event == "DELETE"
    old = Projection(s, table, "OLD", not insert, "a", version)
    now = Projection(s, table, "NEW", not delete, "b", version)
    result = old if direct and delete else now
    compare = not direct or not (insert or delete)
    where = []
    if not direct:
        where.append(f"({old.match} OR {now.match})")
    if compare:
        where.append(f"NOT (CAST({old.data()} AS BINARY) <=> CAST({now.data()} AS BINARY))")
    operation = "delete" if direct and delete else "create" if direct and insert else "update"
    expected = "NULL" if not s.preconditions or direct and insert else old.data(s.preconditions)
    anchor = "(SELECT 1 AS anchor) AS r" if direct else quote(s.root) + " r"
    joins = old.joins + now.joins if compare else result.joins
    return ("INSERT INTO ixl_outbox(event_id,root_event_id,correlation_id,scope_id,object_key,"
            "origin_connection_id,local_key,operation,data,expected) SELECT UUID(),COALESCE(ctx.root_event_id,''),"
            f"COALESCE(ctx.correlation_id,''),{result.scope},'{s.key}',ctx.origin_connection_id,"
            f"{result.identity},'{operation}',{result.data()},{expected} FROM {anchor}"
            f" LEFT JOIN ixl_write_context ctx ON ctx.connection_id=CONNECTION_ID() AND ctx.scope_id={result.scope}"
            + joins + (" WHERE " + " AND ".join(where) if where else "") + " FOR SHARE")


def event_view(s):
    evt = "ixl_evt_" + s.key
    return {evt: "CREATE OR REPLACE SQL SECURITY INVOKER VIEW " + quote(evt)
                 + f" AS SELECT * FROM ixl_outbox WHERE object_key='{s.key}'"}


def statements(s, version=80400):
    result = {"ixl_src_" + s.key: Projection(s, version=version).view(), **event_view(s)}
    for index, table in enumerate(s.tables):
        for event in ("INSERT", "UPDATE", "DELETE"):
            key = f"ixl_cap_{s.key}_{index}_{event[0]}"
            stmt = f"CREATE TRIGGER {quote(key)} AFTER {event} ON {quote(table)} FOR EACH ROW "
            body = capture(s, table, event, version)
            if table == s.root and event == "UPDATE":
                immutable = s.identity + ([s.tenant] if s.tenant else [])
                conditions = [f"NOT (CAST(OLD.{quote(k)} AS BINARY) <=> CAST(NEW.{quote(k)} AS BINARY))" for k in immutable]
                body = ("BEGIN IF " + " OR ".join(conditions) + " THEN SIGNAL SQLSTATE '45000' "
                        "SET MESSAGE_TEXT='immutable-object-key'; END IF; " + body + "; END")
            result[key] = stmt + body
    if version < 80017:
        result = {key: ddl.replace("utf8mb4_0900_bin", "utf8mb4_bin") for key, ddl in result.items()}
    return result
