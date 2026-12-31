import json

from .access import Access
from .db import Fault
from .engine import Engine
from .inbox import document, identifier, valid_id
from .reconciliation_partner import contract
from .reconciliation_worker import process
from .rest_mapping import validate_path
from .shape import require
from .webhooks import Secrets

SUMMARY = """r.run_id,r.connection_id,r.object_key,r.path,r.status,r.issue,r.created_at,r.updated_at,
             r.partner_count,r.local_count,r.equal_count,r.changed_count,c.connection_key"""


def options(cur, user):
    cur.execute("""SELECT p.connection_id,p.object_key,c.connection_key,c.destination,p.fields
                   FROM ixl_permissions p JOIN ixl_connections c USING(scope_id,connection_id)
                   JOIN ixl_objects o USING(object_key)
                   WHERE p.scope_id=%s AND p.direction='inbound' AND p.operation='read'
                   AND c.status='active' AND c.channel='https' AND c.destination IS NOT NULL AND o.status='active'
                   ORDER BY c.connection_key,p.object_key""", (user.scope,))
    pairs = [row for row in cur.fetchall() if "id" in json.loads(row.pop("fields"))]
    cur.execute(f"""SELECT {SUMMARY} FROM ixl_reconciliations r JOIN ixl_connections c USING(scope_id,connection_id)
                    WHERE r.scope_id=%s ORDER BY r.created_at DESC,r.run_id""", (user.scope,))
    return dict(pairs=pairs, runs=list(cur.fetchall()))


def start(cur, db, user, body):
    document(body, {"connection_id", "object_key", "path"})
    scope = user.scope
    connection, key = valid_id(body.get("connection_id")), valid_id(body.get("object_key"), 48)
    path = valid_id(body.get("path"), 1024)
    validate_path(path, False)
    if not db.running() or db.status().get("disk") == "critical":
        raise Fault(503, "unavailable")
    version = contract(cur, db, scope, connection, key)[0]
    require(Secrets(db, scope, connection).get("outbound"), "outbound-credential")
    cur.execute("""SELECT run_id,status FROM ixl_reconciliations WHERE scope_id=%s AND connection_id=%s
                   AND object_key=%s FOR UPDATE""", (scope, connection, key))
    previous = cur.fetchone()
    if previous:
        if previous["status"] in ("partner", "local"):
            raise Fault(409, "conflict")
        cur.execute("DELETE FROM ixl_reconciliations WHERE run_id=%s", (previous["run_id"],))
    run_id = identifier()
    cur.execute("""INSERT INTO ixl_reconciliations(run_id,scope_id,connection_id,object_key,path,contract,status)
                   VALUES(%s,%s,%s,%s,%s,%s,'partner')""", (run_id, scope, connection, key, path, version))
    return dict(run_id=run_id, connection_id=connection)


def proposal(cur, db, scope, run, alias, definition, fields):
    if not db.running():
        raise Fault(503, "unavailable")
    cur.execute("""SELECT reason,changed_fields FROM ixl_reconciliation_rows
                   WHERE run_id=%s AND external_id=%s""", (run["run_id"], alias))
    difference = cur.fetchone()
    require(difference and difference["reason"] in ("different", "partnerMissing"), "not-found")
    if difference["reason"] == "different":
        fields = fields.intersection(json.loads(difference["changed_fields"]))
    data = Engine(db, Access(db)).one(definition, scope, run["connection_id"], alias, fields)
    return dict(proposal={k: json.dumps(v, ensure_ascii=False) for k, v in data.items()})


def results(cur, db, user, body):
    document(body, {"run_id", "after", "external_id"})
    run_id = valid_id(body.get("run_id"))
    after = valid_id(body["after"], 160) if body.get("after") is not None else ""
    cur.execute(f"""SELECT {SUMMARY},r.contract FROM ixl_reconciliations r JOIN ixl_connections c USING(scope_id,connection_id)
                    WHERE r.scope_id=%s AND r.run_id=%s""", (user.scope, run_id))
    run = cur.fetchone()
    if not run:
        raise Fault(404, "not-found")
    version = run.pop("contract")
    items = []
    if run["status"] == "completed":
        current, _, definition, fields, _ = contract(cur, db, user.scope, run["connection_id"], run["object_key"])
        require(current == version, "reconciliation-changed")
        if "external_id" in body:
            return proposal(cur, db, user.scope, run, valid_id(body["external_id"], 160), definition, fields)
        cur.execute("""SELECT external_id,reason,changed_fields FROM ixl_reconciliation_rows
                       WHERE run_id=%s AND external_id>%s ORDER BY external_id LIMIT 31""", (run_id, after))
        for row in cur.fetchall():
            row["changed_fields"] = json.loads(row["changed_fields"]) if row["changed_fields"] else []
            items.append(row)
    return dict(run=run, rows=items[:30], more=len(items) > 30)


def action(cur, db, user, action, body):
    user.require("Admin")
    if action == "reconciliationOptions":
        return options(cur, user)
    if action == "reconciliationStart":
        return start(cur, db, user, body)
    if action == "reconciliationResults":
        with db.tx():
            return results(cur, db, user, body)
    raise Fault(404, "action")
