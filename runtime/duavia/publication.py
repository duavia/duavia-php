import hashlib
import json
from uuid import uuid4

from .access import Access
from .db import Fault
from .engine import Engine
from .rest_delivery import route, stored_route
from .shape import expected_fields, name
from .worker_signals import DISPATCH
from . import masking, rest_transform


class Publication:
    def __init__(self, db):
        self.db = db
        self.access = Access(db)
        self.engine = Engine(db, self.access)

    def destination(self, target, scope, connection, key, op):
        endpoint, snapshot = route(self.db, target, scope, connection, key, op)
        masks = self.access.masks(scope, connection, key)
        if endpoint and masks:
            config = json.dumps([endpoint, masks], sort_keys=True, separators=(",", ":"))
            endpoint = "masked:" + hashlib.md5(config.encode()).hexdigest()
        return endpoint, snapshot

    def fields(self, scope, connection, key, op, data, definition):
        rules = [("inbound", "read"), ("outbound", op)]
        allowed = set(definition["operations"].get("read", {}).get("fields", []))
        if op == "export":
            allowed &= set(definition["operations"].get("export", {}).get("fields", []))
            rules.append(("inbound", "export"))
        for direction, operation in rules:
            allowed &= self.access.fields(scope, connection, key, direction, operation)
            if not allowed or not self.access.matches(scope, connection, key, direction, operation, data):
                return set()
        return allowed

    @staticmethod
    def load_event(cur, identifier):
        cur.execute("SELECT object_key,planned_at FROM ixl_outbox WHERE event_id=%s FOR UPDATE", (identifier,))
        row = cur.fetchone()
        if not row:
            raise Fault(503, "missing-outbox-event")
        if row["planned_at"]:
            return
        key = name(row["object_key"])
        table = "ixl_outbox" if getattr(cur.connection, "mysql_version", 80400) < 80000 else f"ixl_evt_{key}"
        cur.execute(f"SELECT * FROM {table} WHERE event_id=%s", (identifier,))
        event = cur.fetchone()
        if not event:
            raise Fault(503, "missing-event-view")
        data = json.loads(event["data"])
        cur.execute("SELECT definition FROM ixl_objects WHERE object_key=%s", (key,))
        definition = json.loads(cur.fetchone()["definition"])
        return event, definition, data

    def enqueue(self, cur, event, definition, data, route, fields):
        scope, key, op = event['scope_id'], event['object_key'], event['operation']
        cid, local = route['connection_id'], event['local_key'].decode()
        endpoint, snapshot = self.destination(route, scope, cid, key, op)
        if endpoint is None:
            return
        body = {k: event[k] for k in ('event_id', 'root_event_id', 'correlation_id', 'object_key', 'operation', 'batch_id')
                if event[k] is not None}
        body['data'] = self.engine.project(definition, scope, cid, local, data, fields)
        previous = expected_fields(definition['operations'].get(op, {})) & fields
        if previous and event['expected']:
            old = json.loads(event['expected'])
            expected = self.engine.project(definition, scope, cid, local, old, previous)
            if expected:
                body['expected'] = expected
        if snapshot:
            body['_rest'] = stored_route(snapshot)
            rules = rest_transform.masks(snapshot['mapping'])
            for part in ('data', 'expected'):
                if part in body:
                    body[part] = masking.apply(rules, body[part])
        self.insert(cur, scope, cid, key, local, event['event_id'], None, endpoint, body)

    @staticmethod
    def planned(cur, identifier, position):
        cur.execute("UPDATE ixl_outbox SET planned_at=UTC_TIMESTAMP(6),cdc_position=%s WHERE event_id=%s",
                    (json.dumps(position), identifier))

    def plan(self, identifier, position):
        with self.db.sql().cursor() as cur:
            loaded = self.load_event(cur, identifier)
            if not loaded:
                return
            event, definition, data = loaded
            scope, key, op = event["scope_id"], event["object_key"], event["operation"]
            cur.execute("""SELECT c.connection_id,c.destination,c.channel,c.topic_arn,c.queue_url FROM ixl_connections c
                JOIN ixl_scopes s ON c.scope_id=s.scope_id
                WHERE c.scope_id=%s AND c.status='active' AND s.status='active'
                AND (c.destination IS NOT NULL OR (c.channel='aws' AND c.topic_arn IS NOT NULL)
                     OR (c.channel='cloudflare' AND c.queue_url IS NOT NULL))
                ORDER BY c.connection_id FOR SHARE""", (scope,))
            for destination in cur.fetchall():
                connection = destination["connection_id"]
                if connection == event["origin_connection_id"] or event["destination_id"] not in (None, connection):
                    continue
                fields = self.fields(scope, connection, key, op, data, definition)
                if "id" not in fields:
                    continue
                self.enqueue(cur, event, definition, data, destination, fields)
            self.planned(cur, identifier, position)
            return scope

    @staticmethod
    def insert(cur, scope, connection, key, local, event, request, url, body):
        identifier = str(uuid4())
        body = {**body, "delivery_id": identifier}
        cur.execute("""INSERT INTO ixl_deliveries(delivery_id,scope_id,destination_id,object_key,local_key,event_id,
            request_id,routed_to,body) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (identifier, scope, connection, key, local, event, request, url,
             json.dumps(body, ensure_ascii=getattr(cur.connection, "mysql_version", 80400) < 50503)))
        DISPATCH.after_commit(cur.connection, (scope, connection))

    def callback(self, scope, connection, request_id, result, dml=True):
        conn = self.db.dml() if dml else self.db.sql()
        with conn.cursor() as cur:
            cur.execute("""SELECT c.callback,i.object_key,i.correlation_id FROM ixl_connections c
                JOIN ixl_inbox i ON i.scope_id=c.scope_id AND i.connection_id=c.connection_id
                WHERE c.scope_id=%s AND c.connection_id=%s AND i.request_id=%s AND c.callback IS NOT NULL AND c.status='active'""",
                (scope, connection, request_id))
            row = cur.fetchone()
            if row:
                body = {**result, "request_id": request_id, "correlation_id": row["correlation_id"]}
                self.insert(cur, scope, connection, row["object_key"], None, None, request_id, row["callback"], body)

    def permitted(self, job):
        scope, connection, key = job["scope_id"], job["destination_id"], job["object_key"]
        with self.db.sql().cursor() as cur:
            cur.execute("""SELECT c.* FROM ixl_connections c JOIN ixl_scopes s ON c.scope_id=s.scope_id
                WHERE c.scope_id=%s AND c.connection_id=%s AND c.status='active' AND s.status='active'""", (scope, connection))
            target = cur.fetchone()
            if not target or not self.db.running():
                return None
            if job["request_id"]:
                if target["channel"] == "network" or target["callback"] != job["routed_to"]:
                    return None
                cur.execute("""SELECT operation FROM ixl_inbox WHERE request_id=%s AND scope_id=%s AND connection_id=%s
                    AND status IN ('applied','conflict','rejected')""", (job["request_id"], scope, connection))
                request = cur.fetchone()
                return target if request and self.access.allowed(scope, connection, key, "inbound", request["operation"]) else None
            body = json.loads(job["body"])
            cur.execute("""SELECT data,origin_connection_id,destination_id,operation FROM ixl_outbox
                        WHERE scope_id=%s AND object_key=%s AND event_id=%s""",
                        (scope, key, job["event_id"]))
            event = cur.fetchone()
            if (not event or event["origin_connection_id"] == connection or event["destination_id"] not in (None, connection)
                    or event["operation"] != body["operation"] or job["object_key"] != body["object_key"]):
                return None
            data = json.loads(event["data"])
            model = self.access.definition(key)
            fields = self.fields(scope, connection, key, body["operation"], data, model)
            sent = set(body["data"]) | set(body.get("expected", {}))
            if not sent <= fields:
                return None
            endpoint, snapshot = self.destination(target, scope, connection, key, body["operation"])
            if endpoint != job["routed_to"] or stored_route(snapshot) != body.get("_rest"):
                return None
            return dict(target, rest=snapshot)
