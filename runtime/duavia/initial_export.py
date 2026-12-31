from .access import Access
from .db import Fault
from .inbox import _insert, document, identifier, valid_id
from .rest_mapping import has_outbound, lookup


def _authorize(acl, scope, connection, key):
    definition, fields = acl.grant(scope, connection, key, "export")
    if has_outbound(acl.db, scope, connection, key):
        mapping = lookup(acl.db, scope, connection, key, "outbound", "export")
        if not mapping or mapping["fields"].keys() - fields:
            raise Fault(403, "export-mapping")
    acl.filters(scope, connection, definition, "export", fields, None)


def options(cur, db, actor):
    actor.require("Admin")
    cur.execute("""SELECT p.connection_id,c.connection_key,p.object_key
        FROM ixl_permissions p JOIN ixl_connections c USING(scope_id,connection_id)
        LEFT JOIN ixl_initial_exports i USING(scope_id,connection_id,object_key)
        WHERE p.scope_id=%s AND c.status='active' AND c.channel<>'network' AND p.direction='inbound'
        AND p.operation='export' AND i.batch_id IS NULL ORDER BY c.connection_key,p.object_key""", (actor.scope,))
    items = []
    acl = Access(db)
    for pair in cur.fetchall():
        try:
            _authorize(acl, actor.scope, pair["connection_id"], pair["object_key"])
        except Fault as error:
            if error.status not in (403, 404):
                raise
            continue
        items.append(pair)
    return {"items": items}


def start(cur, db, actor, body):
    actor.require("Admin")
    document(body, {"connection_id", "object_key"})
    connection = valid_id(body.get("connection_id"))
    key = valid_id(body.get("object_key"), 48)
    if not db.running():
        raise Fault(503, "unavailable")
    cur.execute("SELECT channel FROM ixl_connections WHERE scope_id=%s AND connection_id=%s FOR SHARE", (actor.scope, connection))
    if (cur.fetchone() or {}).get("channel") == "network":
        raise Fault(403, "denied")
    _authorize(Access(db), actor.scope, connection, key)
    batch, request = identifier(), identifier()
    result = dict(batch_id=batch, request_id=request, status="pending")
    params = actor.scope, connection, key, batch, request
    cur.execute("""INSERT INTO ixl_initial_exports(scope_id,connection_id,object_key,batch_id,request_id)
        VALUES(%s,%s,%s,%s,%s)""", params)
    _insert(cur, request, actor.scope, connection, identifier(), key, "export", None, {}, {}, result=result)
    cur.execute("""INSERT INTO ixl_exports(scope_id,connection_id,object_key,batch_id,request_id)
        VALUES(%s,%s,%s,%s,%s)""", params)
    return result
