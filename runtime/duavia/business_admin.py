import json
import re

from .admin_roles import affected
from .admin_session import random_id
from .business_dispatch import plugins
from .business_http import endpoint
from .db import Fault
from .shape import name, require


WHERE = "scope_id=%s AND object_key=%s AND operation=%s"
OPERATIONS = ("create", "update", "delete")
QUEUE = """ FROM ixl_business_reviews r JOIN ixl_inbox i USING(request_id,scope_id)
            JOIN ixl_connections c USING(scope_id,connection_id)
            WHERE r.scope_id=%s AND r.status='pending' AND i.status='pending'"""


def options(cur, db, scope, body):
    if request := body.get("request_id"):
        cur.execute("SELECT i.object_key,i.operation,i.data,i.expected,r.before_data" + QUEUE
                    + " AND r.request_id=%s", (scope, request))
        item = cur.fetchone()
        if not item:
            raise Fault(409, "conflict")
        data = json.loads(item["data"])
        before = json.loads(item["before_data"]) or {}
        current = {}
        if before:
            cur.execute("SELECT definition FROM ixl_objects WHERE object_key=%s AND definition IS NOT NULL",
                        (item["object_key"],))
            model = cur.fetchone()
            fields = json.loads(model["definition"])["fields"] if model else []
            for field in fields:
                key = field["key"]
                if key in before and not field.get("mapping") and not field.get("internal"):
                    if key in data or item["operation"] == "delete":
                        current[key] = before[key]
        return dict(data=data, expected=json.loads(item["expected"]),
                    current=current)
    cur.execute("SELECT COUNT(*) AS n" + QUEUE, (scope,))
    count = cur.fetchone()["n"]
    if body.get("reviews"):
        page = body.get("page", 0)
        require(type(page) is int and 0 <= page <= 1000000, "page")
        cur.execute("""SELECT r.request_id,i.object_key,i.operation,c.connection_key,i.external_id,r.created_at"""
                    + QUEUE + " ORDER BY r.created_at,r.request_id LIMIT 25 OFFSET %s", (scope, page * 25))
        return dict(reviews=cur.fetchall(), count=count)
    cur.execute("SELECT object_key,operation,mode,target,route_id FROM ixl_business_routes WHERE scope_id=%s", (scope,))
    routes = {(r["object_key"], r["operation"]): r for r in cur.fetchall()}
    cur.execute("""SELECT object_key,definition FROM ixl_objects WHERE definition IS NOT NULL
                   AND status IN ('active','paused') ORDER BY object_key""")
    items = []
    for row in cur.fetchall():
        key = row["object_key"]
        model = json.loads(row["definition"])
        if model.get("writesConfirmed"):
            for op in OPERATIONS:
                if op in model["operations"]:
                    items.append(routes.get((key, op), dict(object_key=key, operation=op, mode="sql")))
    return dict(routes=items, count=count, plugins=sorted({e.name for e in plugins()}),
                procedures=db.config.get("source", {}).get("driver") != "sqlite")


def save(cur, db, scope, body):
    key, op, mode = name(body["object_key"]), body["operation"], body["mode"]
    require(op in OPERATIONS and mode in ("sql", "procedure", "rest", "plugin", "manual"), "business-route")
    cur.execute("SELECT definition FROM ixl_objects WHERE object_key=%s AND definition IS NOT NULL FOR SHARE", (key,))
    item = cur.fetchone()
    model = json.loads(item["definition"]) if item else {}
    require(model.get("writesConfirmed") and op in model["operations"], "operation-denied")
    identity = scope, key, op
    cur.execute("SELECT route_id,mode,target,token FROM ixl_business_routes WHERE " + WHERE + " FOR UPDATE", identity)
    old = cur.fetchone() or {}
    if body.get("route_id") != old.get("route_id"):
        raise Fault(409, "conflict")
    target, token = body.get("target"), None
    if mode == "procedure":
        require(db.config.get("source", {}).get("driver") != "sqlite" and isinstance(target, str)
                and len(target.split(".")) <= 2, "business-procedure")
        for part in target.split("."):
            name(part)
    elif mode == "plugin":
        require(sum(p.name == target for p in plugins()) == 1, "business-plugin")
    elif mode == "rest":
        endpoint(target)
        if body.get("token"):
            require(re.fullmatch(r"[A-Za-z0-9._~+/=-]{1,2048}", body["token"]), "invalid-token")
            token = db.seal(body["token"])
        else:
            require(old.get("mode") == "rest" and target == old["target"] and old["token"], "invalid-token")
            token = old["token"]
    else:
        target = None
    if old and (old["mode"], old["target"], old["token"]) == (mode, target, token):
        return {}
    if old:
        cur.execute("""SELECT 1 FROM ixl_business_reviews r JOIN ixl_inbox i USING(request_id,scope_id)
                       WHERE r.route_id=%s AND i.status IN ('pending','processing') LIMIT 1""", (old["route_id"],))
        if cur.fetchone():
            raise Fault(409, "business-in-progress")
        cur.execute("UPDATE ixl_business_routes SET mode=%s,target=%s,token=%s,route_id=%s WHERE " + WHERE,
                    (mode, target, token, random_id(), *identity))
    else:
        cur.execute("""INSERT INTO ixl_business_routes(scope_id,object_key,operation,mode,target,token,route_id)
                       VALUES(%s,%s,%s,%s,%s,%s,%s)""", (*identity, mode, target, token, random_id()))
    return affected(cur)


def action(cur, db, user, action, body):
    user.require("Admin")
    if action == "businessList":
        return options(cur, db, user.scope, body)
    if action == "businessSave":
        return save(cur, db, user.scope, body)
    if action not in ("businessApprove", "businessReject"):
        raise Fault(404, "action")
    decision = "approved" if action == "businessApprove" else "rejected"
    identity = (user.scope, body["request_id"])
    cur.execute("""UPDATE ixl_business_reviews SET status=%s,decided_by=%s,decided_at=UTC_TIMESTAMP(6)
                   WHERE scope_id=%s AND request_id=%s AND status='pending'""", (decision, user.admin, *identity))
    affected(cur)
    cur.execute("""UPDATE ixl_inbox SET next_attempt_at=UTC_TIMESTAMP(6)
                   WHERE scope_id=%s AND request_id=%s AND status='pending' AND next_attempt_at IS NULL""", identity)
    return affected(cur)


def rotate(rotation, write):
    with rotation.current.tx() as conn, conn.cursor() as cur:
        rotation.owned(cur)
        cur.execute("SELECT route_id,token FROM ixl_business_routes WHERE token IS NOT NULL FOR UPDATE")
        for row in cur.fetchall():
            value = rotation.plain(row["token"])
            if write and not row["token"].startswith(rotation.key + "."):
                cur.execute("UPDATE ixl_business_routes SET token=%s WHERE route_id=%s",
                            (rotation.target.seal(value), row["route_id"]))
                affected(cur)
