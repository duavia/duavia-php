import json

from . import rest_transform
from .access import evaluate
from .admin_integrations import valid_rule
from .db import Fault
from .identities import ExternalKeys
from .object_writes import Writes, check_expected
from .publication import Publication
from .shape import Shape, name, names, require
from .simulation_policy import Policy, record, values


def selected(cur, scope, body):
    if "definition" in body:
        shape = Shape(body["definition"])
        require(shape.key == body["object_key"] and body.get("grants") is not None, "object-key")
        return shape, None
    version, key = body.get("version"), name(body.get("object_key"))
    require(version == "definition" or version == "draft" and scope == "default", "permission")
    cur.execute("SELECT definition,draft,status FROM ixl_objects WHERE object_key=%s", (key,))
    row = cur.fetchone()
    if not row or not row[version]:
        raise Fault(404, "not-found")
    connection = body.get("connection_id")
    target = None
    if connection:
        require(type(connection) is str, "connection")
        cur.execute("""SELECT c.channel,c.destination,c.topic_arn,c.queue_url,c.status,s.status AS scope_status
                       FROM ixl_connections c JOIN ixl_scopes s USING(scope_id)
                       WHERE c.scope_id=%s AND c.connection_id=%s""", (scope, connection))
        target = cur.fetchone()
        if not target:
            raise Fault(404, "connection")
    if body.get("grants") is None:
        if not target or target["status"] != "active" or target["scope_status"] != "active":
            raise Fault(403, "denied")
        if version == "definition" and row["status"] != "active":
            raise Fault(403, "operation-denied")
    return Shape(json.loads(row[version])), target


class Scenario:
    def __init__(self, cur, db, scope, body):
        self.steps = []
        self.cur, self.db, self.scope, self.body = cur, db, scope, body

    def step(self, key):
        self.steps.append(key)

    def simulate(self):
        body, db = self.body, self.db
        self.step("object")
        shape, target = selected(self.cur, self.scope, body)
        self.step("permissions")
        direction, op = body.get("direction"), body.get("operation")
        outbound = direction == "outbound"
        require(direction in ("inbound", "outbound") and
                (op in ("create", "update", "delete") or not outbound and op == "read"), "operation")
        policy = Policy(db, shape, body.get("grants"))
        keys = ExternalKeys(db.sql(), self.scope, body.get("connection_id"))
        ids = (keys.scope, keys.connection, shape.key)
        data, expected = body.get("data", {}), body.get("expected", {})
        require(type(data) is dict and type(expected) is dict, "invalid-fields")
        model, mapping = shape.definition, None
        if outbound:
            allowed = policy.fields(*ids, "outbound", op) & policy.fields(*ids, "inbound", "read")
            if "id" not in allowed:
                raise Fault(403, "fields-denied")
        elif op == "read":
            _, readable = policy.grant(*ids, op)
            allowed = readable
            if body.get("fields") is not None:
                requested = set(names(body["fields"]))
                if not requested or not requested <= allowed:
                    raise Fault(403, "fields-denied")
                allowed = requested
        else:
            require(op != "delete" or not data, "delete-fields")
            Writes(shape, keys, policy).check_fields(op, data, expected)
            allowed = set(data)
        self.step("identity")
        external = body.get("external_id")
        if external and not policy.rules:
            require(type(external) is str and len(external) <= 160 and target
                    and body["version"] == "definition" and policy.rules is None, "identity")
            if op == "create" and not outbound:
                if keys.find(shape.key, "external_id", external):
                    raise Fault(409, "identity-conflict")
                current = {}
            else:
                current = record(db, keys, shape, external, data.keys() | expected.keys())
        else:
            current = values(shape, body, "current")
            if external:
                current["id"] = external
        self.step("fields")
        if outbound:
            self.step("record_filter")
            policy.read_filter(keys.scope, keys.connection, model)
            publication = Publication(db)
            publication.access = policy
            allowed = publication.fields(*ids, op, current, model)
            if "id" not in allowed:
                raise Fault(403, "filter-denied")
            if target and policy.rules is None:
                self.step("destination")
                url, snapshot = publication.destination(target, *ids, op)
                require(url and (target["destination"] or target["channel"] == "aws" and target["topic_arn"]
                                or target["channel"] == "cloudflare" and target["queue_url"]), "destination")
                if snapshot:
                    mapping = snapshot["mapping"]
                    mapped = set(mapping["fields"])
                    require(mapped <= allowed, "invalid-fields")
                    allowed = mapped
        elif op == "read":
            self.step("record_filter")
            query = body.get("filters")
            if query is not None:
                valid_rule(query, shape.fields)
            rule = policy.filters(keys.scope, keys.connection, model, op, readable, query)
            if rule and not body.get("list") and not evaluate(rule, current):
                raise Fault(403, "filter-denied")
        else:
            refs = keys if target and policy.rules is None else None
            raw = values(shape, body, "data", refs)
            previous = values(shape, body, "expected", refs)
            if op != "create":
                self.step("record_filter")
                if not policy.matches(*ids, direction, op, current):
                    raise Fault(403, "filter-denied")
                self.step("expected")
                check_expected(shape, op, current, raw, previous)
            if op != "delete":
                self.step("after")
                if not policy.matches(*ids, direction, op, current | raw):
                    raise Fault(403, "filter-denied")
            current = raw
        fields = [k for k, f in shape.fields.items() if k in allowed and not f.get("internal")]
        preview = {} if external and not policy.rules else {key: current[key] for key in fields if key in current}
        if outbound or op == "read":
            preview = policy.mask(*ids, preview)
            if mapping:
                preview = rest_transform.apply(mapping, preview)
        return dict(status="allowed", fields=fields, preview=preview, steps=self.steps)
