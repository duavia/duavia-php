import json

from .db import Fault
from .shape import require
from .simulation_run import Scenario


def options(cur, user):
    cur.execute("SELECT object_key,label,definition,draft,status FROM ixl_objects ORDER BY object_key")
    objects = []
    for row in cur.fetchall():
        for version in ("definition", "draft"):
            if not row[version] or version == "draft" and user.scope != "default":
                continue
            obj = json.loads(row[version])
            objects.append(dict(object_key=row["object_key"], version=version, status=row["status"],
                                label=obj.get("label") or row["label"], operations=obj.get("operations", {}),
                                fields=[{k: f[k] for k in ("key", "type", "mapping", "internal", "nullable")
                                         if k in f} for f in obj.get("fields", []) if f.get("key")]))
    cur.execute("""SELECT connection_id,connection_key FROM ixl_connections
                   WHERE scope_id=%s ORDER BY connection_key""", (user.scope,))
    return dict(objects=objects, connections=list(cur.fetchall()))


def run(cur, db, scope, body):
    scenario = Scenario(cur, db, scope, body)
    try:
        return scenario.simulate()
    except Fault as fault:
        if fault.status >= 500:
            raise
        state = "conflict" if fault.status == 409 else "denied" if fault.status in (403, 404) else "invalid"
        return dict(status=state, code=fault.code, steps=scenario.steps)
    except (KeyError, ValueError, TypeError, AttributeError):
        return dict(status="invalid", code="invalid-fields", steps=scenario.steps)


def action(cur, db, user, action, body):
    user.require("Admin")
    if action == "simulationOptions":
        return options(cur, user)
    require(action == "simulationRun" and not ({"definition", "list"} & body.keys()), "action")
    return run(cur, db, user.scope, dict(body, form=True))


def simulate(db, scope, connection_id, object_key, operation, *, external_id=None, data=None, expected=None,
             fields=None, filters=None, definition=None, permission=None):
    body = dict(version="definition", object_key=object_key, connection_id=connection_id, direction="inbound",
                operation=operation, external_id=external_id, fields=fields, filters=filters,
                data=data if data is not None else {}, expected=expected if expected is not None else {})
    denied = dict(allowed=False, conflict=False, code="invalid-document", fields=[])
    if operation not in ("read", "create", "update", "delete"):
        return denied
    if external_id is not None and (not isinstance(external_id, str) or not external_id.isprintable()
                                    or not 1 <= len(external_id) <= 160):
        return denied
    if operation == "read" and (body["data"] or body["expected"]):
        return denied
    if operation != "read" and (fields is not None or filters is not None):
        return denied
    if definition is not None:
        if type(definition) is not dict or type(permission) is not dict:
            return denied
        body["definition"] = definition
        body["grants"] = [dict(permission, direction="inbound", operation=operation)]
        if operation != "read" and "read" in permission:
            if type(permission["read"]) is not dict:
                return denied
            body["grants"].append(dict(permission["read"], direction="inbound", operation="read"))
        if "current" in permission:
            body["current"] = permission["current"]
    elif permission is not None or not connection_id:
        return denied
    if operation in ("update", "delete") and not external_id and "current" not in body:
        return dict(denied, code="invalid-id")
    body["list"] = operation == "read" and not external_id and "current" not in body
    with db.sql().cursor() as cur:
        result = run(cur, db, scope, body)
    ok = result["status"] == "allowed"
    code = result.get("code", "ok")
    if code in ("not-found", "filter-denied", "partner-owner"):
        code = "denied"
    return dict(allowed=ok, conflict=result["status"] == "conflict", code=code, fields=result.get("fields", []))
