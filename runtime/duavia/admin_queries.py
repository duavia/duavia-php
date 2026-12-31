import re
from datetime import datetime, timezone

from .db import Fault
from . import admin_aws, admin_networks
from .shape import require

VIEWS = {
    "objects": ("ixl_objects", None, "updated_at", "object_key,label,status,(draft IS NOT NULL) AS changes,updated_at"),
    "connections": ("ixl_connections", "scope_id", "connection_key",
                    "connection_key,channel,status,connection_id,destination,callback,relay,"
                    "topic_arn,queue_url,inbound_queue_url,sns_dlq,sqs_dlq"),
    "credentials": ("ixl_credentials", "scope_id", "valid_from",
                    "connection_id,kind,credential_id,status,valid_from,expires_at,revoked_at"),
    "permissions": ("ixl_permissions", "scope_id", "object_key",
                    "object_key,connection_id,direction,operation,fields,record_filter,masks"),
    "identities": ("ixl_identity_map m JOIN ixl_connections c USING(scope_id,connection_id)", "m.scope_id", "object_key",
                   "object_key,connection_key,external_id,CONVERT(local_key USING utf8mb4) AS identity_key,"
                   "m.status AS status,connection_id,logical_identity"),
    "inbox": ("ixl_inbox", "scope_id", "created_at",
              "created_at,object_key,operation,status,connection_id,correlation_id,request_id,external_id,"
              "attempt_no,updated_at,next_attempt_at,result"),
    "outbox": ("ixl_outbox", "scope_id", "created_at",
               "created_at,object_key,operation,planned_at,COALESCE(origin_connection_id,destination_id) AS connection_id,correlation_id,"
               "event_id,root_event_id,batch_id,cdc_position"),
    "deliveries": ("ixl_deliveries d LEFT JOIN ixl_outbox o ON d.scope_id=o.scope_id AND o.event_id=d.event_id "
                   "LEFT JOIN ixl_inbox i ON d.scope_id=i.scope_id AND i.connection_id=d.destination_id AND i.request_id=d.request_id",
                   "d.scope_id", "created_at", "d.created_at AS created_at,d.object_key AS object_key,d.status AS status,"
                   "d.destination_id AS connection_id,d.attempt_no AS attempt_no,d.error_code AS error_code,"
                   "d.next_attempt_at AS next_attempt_at,d.delivery_id AS delivery_id,d.event_id AS event_id,"
                   "d.request_id AS request_id,COALESCE(o.correlation_id,i.correlation_id) AS correlation_id"),
    "exports": ("ixl_exports", "scope_id", "created_at", "created_at,object_key,status,captured,batch_id,connection_id,request_id"),
    "access": ("ixl_admins a JOIN ixl_admin_roles r ON r.admin_id=a.admin_id", "r.scope_id", "login",
               "login,role,status,created_at,invite_until,a.admin_id AS admin_id"),
    "audit": ("ixl_audit", "scope_id", "created_at", "created_at,actor,operation,resource,result,correlation_id,audit_id,changes AS differences"),
    "migrations": ("ixl_ddl_steps", None, "started_at", "started_at,object_key,object_name,status,error_code,plan_id,step_no,finished_at"),
    "scopes": ("ixl_scopes", None, "scope_key", "scope_id,scope_key,tenant_id,status"),
}


def records(cur, actor, body):
    view = body.get("view")
    if not isinstance(view, str) or view not in VIEWS:
        raise Fault(404, "view")
    if view in {"access", "scopes", "credentials"}:
        actor.require("Admin", view == "scopes")
    table, scope, default, projection = VIEWS[view]
    version = getattr(cur.connection, "mysql_version", 80400)
    if version < 50503:
        identity = "local_key" if version < 40100 else "CONVERT(local_key USING utf8)"
        projection = projection.replace("CONVERT(local_key USING utf8mb4)", identity)
    columns = {expr.split()[-1]: expr.split(" AS ")[0] for expr in re.split(r",(?![^()]*\))", projection)}
    names = list(columns)
    key = body.get("sort", default)
    page = body.get("page", 0)
    require(key in names and type(page) is int and 0 <= page <= 100000000, "invalid")
    where = f" WHERE {scope}=%s" if scope else ""
    args = [actor.scope] if scope else []
    sql = f"SELECT {projection} FROM {table}" + (where or " WHERE 1=1")
    filters = body.get("filters", {})
    require(isinstance(filters, dict) and all(isinstance(v, str) and len(v) <= 256 for v in filters.values()), "filters")
    if filters.get("channel") and "connection_id" in names and "channel" not in names:
        cur.execute("SELECT connection_id FROM ixl_connections WHERE scope_id=%s AND channel=%s",
                    (actor.scope, filters["channel"]))
        choices = [item["connection_id"] for item in cur.fetchall()]
        if not choices:
            return dict(columns=names, rows=[], more=False)
        sql += f" AND {columns['connection_id']} IN %s"
        args.append(tuple(choices))
    for name in names:
        if filters.get(name):
            sql += f" AND {columns[name]}=%s"
            args.append(filters[name])
    if "created_at" in names:
        for name, op in (("from", ">="), ("to", "<")):
            if filters.get(name):
                sql += f" AND {columns['created_at']}{op}%s"
                try:
                    args.append(datetime.fromisoformat(filters[name]).astimezone(timezone.utc).replace(tzinfo=None))
                except (ValueError, OverflowError):
                    raise Fault(422, "filters") from None
    sql += f" ORDER BY {columns[key]} " + ("ASC" if body.get("asc") else "DESC")
    skip = {key, "fields", "record_filter", "masks", "result", "cdc_position", "destination", "callback", "differences",
            "topic_arn", "queue_url", "inbound_queue_url", "sns_dlq", "sqs_dlq"}
    sql += "".join("," + expr for name, expr in columns.items() if name not in skip)
    cur.execute(sql + f" LIMIT {page * 30},31", tuple(args) or None)
    items = list(cur.fetchall())
    if view == "connections":
        admin_networks.attach(cur, actor.scope, items[:30])
    if view == "access":
        names.insert(4, "sessions")
        ids = tuple({r["admin_id"] for r in items})
        if ids:
            cur.execute("""SELECT admin_id,COUNT(*) AS total FROM ixl_sessions WHERE admin_id IN %s
                           AND expires_at>UTC_TIMESTAMP(6) GROUP BY admin_id""", (ids,))
            counts = {r["admin_id"]: r["total"] for r in cur.fetchall()}
            for row in items:
                row["sessions"] = counts.get(row["admin_id"], 0)
    return dict(columns=names, more=len(items) > 30, rows=items[:30])


def attempts(cur, actor, body):
    cur.execute("""SELECT a.attempt_no,a.started_at,a.finished_at,a.status,a.http_status,a.error_code
                   FROM ixl_delivery_attempts a JOIN ixl_deliveries d ON d.delivery_id=a.delivery_id
                   WHERE d.scope_id=%s AND d.delivery_id=%s ORDER BY a.attempt_no DESC""",
                (actor.scope, body.get("delivery_id")))
    return list(cur.fetchall())


def catalog(cur, actor):
    cur.execute("SELECT object_key,definition FROM ixl_objects WHERE status='active' AND definition IS NOT NULL ORDER BY object_key")
    objects = list(cur.fetchall())
    cur.execute("""SELECT connection_id,connection_key,channel,status FROM ixl_connections
                   WHERE scope_id=%s ORDER BY connection_key""", (actor.scope,))
    result = dict(objects=objects, connections=list(cur.fetchall()))
    if "Admin" in actor.roles:
        from .connectors import CATALOG
        result["connectors"] = {key: item["label"] for key, item in CATALOG.items()}
        result["aws"] = admin_aws.options(cur, actor)
    return result
