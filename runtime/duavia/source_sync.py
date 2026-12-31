import json
from contextlib import nullcontext
from itertools import islice
from uuid import uuid4

from .db import Fault
from .mysql_catalog import rows, execute
from .object_writes import Writes
from .shape import Shape, require
from .source_cdc import pending, synchronize_native
from .source_db import source_connection
from .source_projection import Projection


def batches(records, size=250):
    records = iter(records)
    while batch := list(islice(records, size)):
        yield batch


def initialize_rows(conn, source, shape):
    execute(conn, "DELETE FROM ixl_source_rows WHERE object_key=%s", shape.key)
    with conn.cursor() as cur:
        for batch in batches(Projection(source, shape).records()):
            cur.executemany("INSERT INTO ixl_source_rows(object_key,scope_id,local_key,data) VALUES(%s,%s,%s,%s)",
                            [(shape.key, scope, data["id"], json.dumps(data)) for scope, data in batch])


def change(conn, shape, scope, old, new, origin=None, root=None, correlation=None):
    if old == new:
        return
    record = new or old
    key = shape.key, scope, record["id"]
    operation = "delete" if new is None else "create" if old is None else "update"
    payload = json.dumps(record)
    expected = json.dumps({k: old[k] for k in shape.preconditions}) if old and shape.preconditions else None
    legacy = getattr(conn, "mysql_version", 80400) < 80000
    if new and legacy:
        if old is None:
            execute(conn, "INSERT INTO ixl_source_rows(object_key,scope_id,local_key,data) VALUES(%s,%s,%s,%s)", *key, payload)
        else:
            execute(conn, "UPDATE ixl_source_rows SET data=%s WHERE object_key=%s AND scope_id=%s AND local_key=%s", payload, *key)
    elif new:
        execute(conn, """INSERT INTO ixl_source_rows(object_key,scope_id,local_key,data) VALUES(%s,%s,%s,%s)
                      AS incoming ON DUPLICATE KEY UPDATE data=incoming.data""", *key, payload)
    else:
        execute(conn, "DELETE FROM ixl_source_rows WHERE object_key=%s AND scope_id=%s AND local_key=%s", *key)
    event = str(uuid4())
    execute(conn, """INSERT INTO ixl_outbox(event_id,root_event_id,correlation_id,origin_connection_id,
            object_key,scope_id,local_key,operation,data,expected) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            event, root or event, correlation or event, origin, *key, operation, payload, expected)
    if legacy:
        from .mysql_outbox import context
        context(conn, *key, root or event, operation, payload)


def previous_rows(conn, key, pairs, lock=False):
    query = "SELECT scope_id,local_key,data FROM ixl_source_rows WHERE object_key=%s AND "
    suffix = " FOR UPDATE" if lock else ""
    if getattr(conn, "mysql_version", 80400) < 40100:
        where = " OR ".join(["(scope_id=%s AND local_key=%s)"] * len(pairs))
        return rows(conn, query + "(" + where + ")" + suffix, key, *(v for pair in pairs for v in pair))
    return rows(conn, query + "(scope_id,local_key) IN %s" + suffix, key, pairs)


def compare(db, conn, source, shape, monitored=False):
    seen = set()
    for batch in batches(Projection(source, shape).records(monitored)):
        if not db.running():
            raise Fault(503, "paused")
        pairs = tuple((scope, row["id"].encode()) for scope, row in batch)
        previous = previous_rows(conn, shape.key, pairs)
        old = {(p["scope_id"], p["local_key"]): json.loads(p["data"]) for p in previous}
        for pair, (scope, data) in zip(pairs, batch):
            require(pair not in seen, "duplicate-source-key")
            seen.add(pair)
            change(conn, shape, scope, old.get(pair), data)
    last = ("", b"")
    while True:
        batch = rows(conn, """SELECT scope_id,local_key FROM ixl_source_rows
            WHERE object_key=%s AND (scope_id>%s OR (scope_id=%s AND local_key>%s)) ORDER BY scope_id,local_key LIMIT 500""",
            shape.key, last[0], *last)
        if not batch:
            break
        for item in batch:
            last = (item["scope_id"], item["local_key"])
            if last not in seen:
                data = rows(conn, """SELECT data FROM ixl_source_rows
                          WHERE object_key=%s AND scope_id=%s AND local_key=%s""", shape.key, *last)[0]
                change(conn, shape, last[0], json.loads(data["data"]), None)


def synchronize(db, monitored=False, tables=None):
    if "source" not in db.config or (not monitored and synchronize_native(db, compare, change)):
        return
    skipped = set()
    lock = " FOR UPDATE" if monitored else " FOR UPDATE SKIP LOCKED"
    for item in rows(db.sql(), "SELECT object_key FROM ixl_objects WHERE status='active' ORDER BY object_key"):
        key = item["object_key"]
        if not db.running():
            return
        with db.tx() as conn:
            model = rows(conn, "SELECT definition FROM ixl_objects WHERE object_key=%s AND status='active'" + lock, key)
            if not model:
                continue
            shape = Shape(json.loads(model[0]["definition"]))
            if tables is not None and not any(t.lower() in tables for t in shape.tables):
                continue
            if pending(conn, key):
                skipped.update(t.lower() for t in shape.tables)
                continue
            with source_connection(db) as source:
                compare(db, conn, source, shape, monitored)
    return skipped


def write_source(db, acl, shape, keys, op, external, data, expected, root, correlation, request):
    require(db.config["source"]["writes"], "source-read-only")
    internal = db.config["source"].get("internal")
    with (db.tx() if internal else nullcontext()) as guard, source_connection(db, write=True) as source:
        if internal:
            active = rows(guard, "SELECT definition FROM ixl_objects WHERE object_key=%s AND status='active' FOR SHARE", shape.key)
            if not active or json.loads(active[0]["definition"]) != shape.definition:
                raise Fault(503, "object-changed")
        previous = [] if internal else source.query("SELECT payload FROM ixl_receipts WHERE request_id=%s", request)
        if previous:
            receipt = json.loads(previous[0]["payload"])
            before, after, external = receipt["old"], receipt["new"], receipt["external"]
            if op == "create":
                keys.external(shape.key, after["id"], external)
        else:
            writes = Writes(shape, keys, acl, source)
            external = writes.apply(op, external, data, expected, root, correlation, request)
            before, after = writes.before, writes.after
            if before is None and after is None:
                return external
            if not internal:
                payload = json.dumps(dict(old=before, new=after, external=external))
                source.change("INSERT INTO ixl_receipts(request_id,payload) VALUES(%s,%s)", request, payload)
        record = before or after
        stored = rows(keys.db, """SELECT data FROM ixl_source_rows WHERE object_key=%s AND scope_id=%s
                      AND local_key=%s FOR UPDATE""", shape.key, keys.scope, record["id"])
        old = json.loads(stored[0]["data"]) if stored else None
        change(keys.db, shape, keys.scope, old, before)
        change(keys.db, shape, keys.scope, before, after, keys.connection, root, correlation)
        return external
