from uuid import uuid4

from .events import publish
from .mysql_catalog import rows, execute
from .publication import Publication
from .worker_signals import OUTBOX


def plan(db):
    db.update_status(cdc="running", cdc_lag_ms=0)
    publication = Publication(db)
    while db.running():
        with db.tx() as conn:
            batch = rows(conn, """SELECT event_id,outbox_order FROM ixl_outbox
                        WHERE planned_at IS NULL ORDER BY outbox_order LIMIT 100 FOR UPDATE""")
            scopes = set()
            for item in batch:
                if not db.running():
                    break
                point = dict(file="outbox", pos=4, row=item["outbox_order"])
                scope = publication.plan(item["event_id"], point)
                if scope:
                    scopes.add(scope)
        for scope in scopes:
            publish(scope)
        if len(batch) < 100:
            return


def context(conn, key, scope, local, root, operation, payload):
    OUTBOX.after_commit(conn)
    execute(conn, """INSERT INTO ixl_causality(scope_id,root_event_id,object_key,logical_identity,operation,effect)
            VALUES(%s,%s,%s,MD5(%s),%s,%s) ON DUPLICATE KEY UPDATE effect=%s""",
            scope, root, key, local, operation, payload, payload)
    if operation == "delete":
        execute(conn, """UPDATE ixl_identity_map SET status='deleted'
                WHERE scope_id=%s AND object_key=%s AND local_key=%s""", scope, key, local)


def export(conn, batch, key, local, scope, connection, payload):
    execute(conn, """INSERT INTO ixl_outbox(event_id,root_event_id,correlation_id,batch_id,
            scope_id,object_key,destination_id,local_key,operation,data)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,'export',%s)""", str(uuid4()), batch, batch, batch,
            scope, key, connection, local, payload)
    OUTBOX.after_commit(conn)
