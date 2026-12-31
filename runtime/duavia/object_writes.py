import json
from . import business_dispatch as business
from .db import Fault
from .identities import as_str
from .mysql_catalog import rows, execute
from .mysql_dml import Dml
from .mysql_reads import Reads
from .shape import require


def equivalent(record, data):
    return all(k in record and type(record[k]) is type(v) and record[k] == v for k, v in data.items())


def check_expected(shape, op, current, raw, expected_normalized):
    for key in shape.operations[op].get("expectedOnChange", []):
        if key in raw and not equivalent(current, {key: raw[key]}):
            require(key in expected_normalized, "expected-required-" + key)
    if not equivalent(current, expected_normalized):
        raise Fault(409, "expected-mismatch")


class Writes:
    def __init__(self, shape, keys, access, source=None):
        self.s, self.keys, self.access = shape, keys, access
        self.source = source
        self.before = self.after = None
        self.db = keys.db
        self.identity = (keys.scope, keys.connection, shape.key, "inbound")

    def check_fields(self, op, data, expected):
        rule = self.s.operations.get(op)
        if rule is None or not self.s.definition.get("writesConfirmed") or not self.access.allowed(*self.identity, op):
            raise Fault(403, "operation-denied")
        allowed = self.access.fields(*self.identity, op) & set(rule.get("fields", []))
        if not data.keys() <= allowed or any("target" not in self.s.fields[k] for k in data):
            raise Fault(403, "field-denied")
        require(set(rule.get("required", [])) <= data.keys(), "missing-required")
        require(op != "update" or data, "empty-update")
        protected = set(rule.get("expected", []))
        require(protected <= expected.keys(), "expected-required")
        protected.update(rule.get("expectedOnChange", []))
        if expected and not expected.keys() <= protected & self.access.fields(*self.identity, "read"):
            raise Fault(403, "expected-denied")

    def replay(self, root, local, op, data):
        if not root or not local:
            return False
        previous = rows(self.db, """SELECT operation,effect FROM ixl_causality
            WHERE scope_id=%s AND root_event_id=%s AND object_key=%s AND logical_identity=MD5(%s) FOR UPDATE""",
            self.keys.scope, root, self.s.key, local)
        if not previous:
            return False
        row = previous[0]
        if row["operation"] != op or not row["effect"] or not equivalent(json.loads(row["effect"]), data):
            raise Fault(409, "causal-conflict")
        return True

    def read(self, local, op):
        if self.source:
            from .source_reads import SourceReads
            record = SourceReads(self.source, self.s, self.keys).one(local, lock=True)
        else:
            record = Reads(self.s, self.keys).one(local, lock=True)
        if not self.access.matches(*self.identity, op, record):
            raise Fault(404, "not-found")
        return record

    def apply(self, op, external, data, expected, root, correlation, request):
        self.check_fields(op, data, expected)
        setting = business.route(self.db, self.keys.scope, self.s.key, op, request)
        dml = Dml(self.s, self.keys, self.source)
        mapped = self.keys.find(self.s.key, "external_id", external, True) if external else None
        local = as_str(mapped["local_key"]) if mapped else None
        raw = dml.normalize(data, setting["mode"] != "rest")
        if self.replay(root, local, op, raw):
            return external
        if op == "create":
            if mapped:
                raise Fault(409, "identity-conflict")
            if root and rows(self.db, """SELECT 1 FROM ixl_causality WHERE scope_id=%s AND object_key=%s AND root_event_id=%s
                                      LIMIT 1 FOR UPDATE""", self.keys.scope, self.s.key, root):
                raise Fault(409, "identity-unresolved")
        else:
            if not mapped or mapped["status"] != "active":
                raise Fault(404, "not-found")
            if setting.get("status") == "dispatch":
                self.before = setting["before"]
                if self.before["id"] != local or not self.access.matches(*self.identity, op, self.before):
                    raise Fault(409, "business-review-changed")
            else:
                self.before = self.read(local, op)
        normalized = dml.normalize(expected)
        if op != "create":
            check_expected(self.s, op, self.before, raw, normalized)
        if business.defer(self.db, setting, self.keys.scope, request, self.before):
            self.before = None
            return None
        context = setting["mode"] != "rest" and self.source is None
        if context:
            execute(self.db, """INSERT INTO ixl_write_context(connection_id,scope_id,origin_connection_id,correlation_id,root_event_id)
                                VALUES(CONNECTION_ID(),%s,%s,%s,%s)""", self.keys.scope, self.keys.connection, correlation, root)
        payload = dict(request_id=request, scope_id=self.keys.scope, connection_id=self.keys.connection,
                       object_key=self.s.key, operation=op, external_id=external,
                       local_key=json.loads(local) if local else None, data=raw, expected=normalized,
                       correlation_id=correlation, root_event_id=root)
        if setting["mode"] not in ("manual", "sql"):
            payload["record_filter"] = self.access.filter(*self.identity, op)
        local = business.apply(dml, self.access.db, setting, local, payload)
        if op != "delete":
            self.after = self.read(local, op)
        if op == "create":
            external = self.keys.external(self.s.key, local, external)
        if root:
            body = json.dumps(raw)
            execute(self.db, """
                INSERT INTO ixl_causality(scope_id,root_event_id,object_key,logical_identity,request_id,operation,effect)
                VALUES(%s,%s,%s,MD5(%s),%s,%s,%s) ON DUPLICATE KEY UPDATE request_id=%s,operation=%s,effect=%s
            """, self.keys.scope, root, self.s.key, local, request, op, body, request, op, body)
        if context:
            execute(self.db, "DELETE FROM ixl_write_context WHERE connection_id=CONNECTION_ID()")
        return external
