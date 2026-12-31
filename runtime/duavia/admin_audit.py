import hashlib
import json
import re
from .admin_roles import settings


def resource(action, body):
    for key in ("delivery_id", "object_key", "connection_id", "credential_id", "login", "scope_key", "connection_key"):
        value = body.get(key)
        if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9._@+-]{1,128}", value):
            return value
    return action


def snapshot(cur, db, actor, action, body):
    scope = actor.scope
    if action == "restMapping":
        actor.require("Admin")
        cur.execute("""SELECT connection_id,object_key,direction,operation,method,path,format,root,fields
                       FROM ixl_rest_mappings WHERE scope_id=%s AND connection_id=%s AND object_key=%s
                       AND direction=%s AND operation=%s""",
                    (scope, body.get("connection_id"), body.get("object_key"), body.get("direction"), body.get("operation")))
        row = cur.fetchone()
        if row and row["format"] == "ngds":
            stored = json.loads(row["fields"])
            row.update(fields=stored["paths"], schema_id=hashlib.md5(stored["schema"].encode()).hexdigest())
        return row
    if action == "initialExport":
        actor.require("Admin")
        cur.execute("""SELECT object_key,connection_id,batch_id,request_id FROM ixl_initial_exports
                       WHERE scope_id=%s AND connection_id=%s AND object_key=%s""",
                    (scope, body.get("connection_id"), body.get("object_key")))
        return cur.fetchone()
    if action in ("grant", "ungrant", "invite", "signout", "enable", "disable"):
        cur.execute("""SELECT a.login,a.status,r.role FROM ixl_admins a JOIN ixl_admin_roles r USING(admin_id)
                       WHERE r.scope_id=%s AND a.login=%s ORDER BY r.role""", (scope, body.get("login")))
        return list(cur.fetchall())
    if action in ("connection", "connectionState"):
        if body.get("connection_id"):
            cur.execute("""SELECT connection_key,channel,status,relay,topic_arn,queue_url,inbound_queue_url,sns_dlq,sqs_dlq FROM ixl_connections
                        WHERE scope_id=%s AND connection_id=%s""", (scope, body["connection_id"]))
        else:
            cur.execute("""SELECT connection_key,channel,status,relay,topic_arn,queue_url,inbound_queue_url,sns_dlq,sqs_dlq FROM ixl_connections
                        WHERE scope_id=%s AND connection_key=%s""", (scope, body.get("connection_key")))
        return cur.fetchone()
    if action in ("revoke", "credential"):
        cur.execute("""SELECT kind,status,valid_from,revoked_at FROM ixl_credentials
                       WHERE scope_id=%s AND credential_id=%s""", (scope, body.get("credential_id")))
        return cur.fetchone()
    if action in ("replay", "abandon"):
        cur.execute("""SELECT status,attempt_no FROM ixl_deliveries WHERE scope_id=%s AND delivery_id=%s""",
                    (scope, body.get("delivery_id")))
        return cur.fetchone()
    if action == "permission":
        cur.execute("""SELECT object_key,operation,direction,fields,(record_filter IS NOT NULL) AS filtered FROM ixl_permissions
                       WHERE scope_id=%s AND connection_id=%s AND object_key=%s AND direction=%s AND operation=%s""",
                    (scope, body.get("connection_id"), body.get("object_key"), body.get("direction"), body.get("operation")))
        return cur.fetchone()
    if action in ("apply", "draft", "objectState"):
        cur.execute("SELECT status,draft,definition FROM ixl_objects WHERE object_key=%s", (body.get("object_key"),))
        row = cur.fetchone()
        if row:
            result = {"status": row["status"]}
            for key in ("draft", "definition"):
                if not row[key]:
                    continue
                spec = json.loads(row[key])
                if isinstance(spec.get("fields"), list) and isinstance(spec.get("operations"), dict):
                    result[key] = {"fields": [f["key"] for f in spec["fields"] if isinstance(f, dict)
                                   and isinstance(f.get("key"), str) and f["key"].isidentifier()],
                                   "operations": sorted(set(spec["operations"]) & {"read", "create", "update", "delete", "export"})}
            return result
    if action == "saveSettings":
        return settings(cur)
    if action in ("pause", "resume", "reconcile"):
        status = db.status()
        return {key: status[key] for key in ("running", "cdc", "paused")}
