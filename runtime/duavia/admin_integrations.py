import base64
import json
import re
import secrets

from .access import Access, owner_restricted
from . import admin_aws, admin_networks, cloudflare_queues, connectors, masking
from .admin_roles import affected, settings
from .admin_session import random_id
from .db import Fault
from .delivery import Delivery
from .engine import Engine
from .identities import ExternalKeys, parse_field
from .shape import Shape, require, names


def connection(cur, db, actor, body):
    actor.require("Admin")
    channel, key = body.get("channel"), body.get("connection_key")
    require(channel in ("https", "aws", "cloudflare") and isinstance(key, str) and key.strip() and len(key) <= 96, "connection-key")
    networks = admin_networks.normalize(body["allowed_ips"]) if "allowed_ips" in body else None
    destination, callback = body.get("destination") or None, body.get("callback") or None
    transport = Delivery(db)
    for endpoint in (destination, callback):
        if endpoint:
            transport.validate(endpoint)
    identifier = body.get("connection_id") or random_id()
    if body.get("connection_id"):
        cur.execute("""SELECT connection_id FROM ixl_connections WHERE scope_id=%s AND connection_id=%s FOR UPDATE""",
                    (actor.scope, identifier))
        if not cur.fetchone():
            raise Fault(404, "connection")
    if channel == "cloudflare":
        queues, credentials = cloudflare_queues.configure(cur, db, actor.scope, identifier, body)
    else:
        queues, credentials = admin_aws.route(cur, db, actor, identifier, body, transport)
    urls = tuple(v for v in queues[1:3] if v)
    if urls:
        cur.execute("""SELECT connection_id FROM ixl_connections WHERE NOT (scope_id=%s AND connection_id=%s)
                       AND (queue_url IN %s OR inbound_queue_url IN %s) LIMIT 1 FOR UPDATE""",
                    (actor.scope, identifier, urls, urls))
        if cur.fetchone():
            raise Fault(409, "queue-owner")
    if body.get("connection_id"):
        cur.execute("""SELECT 1 FROM ixl_rest_mappings WHERE scope_id=%s AND connection_id=%s
                       AND direction='outbound' LIMIT 1""", (actor.scope, identifier))
        if cur.fetchone():
            from .rest_mapping import validate_base
            require(channel == "https" or queues[1], "invalid-endpoint")
            validate_base(destination)
    values = (key, channel, destination, callback, *queues, bool(body.get("relay")), actor.scope, identifier)
    if body.get("connection_id"):
        cur.execute("""UPDATE ixl_connections SET connection_key=%s,channel=%s,destination=%s,callback=%s,
                       topic_arn=%s,queue_url=%s,inbound_queue_url=%s,sns_dlq=%s,sqs_dlq=%s,relay=%s
                       WHERE scope_id=%s AND connection_id=%s""", values)
    else:
        cur.execute("""INSERT INTO ixl_connections(connection_key,channel,destination,callback,topic_arn,queue_url,
                    inbound_queue_url,sns_dlq,sqs_dlq,relay,scope_id,connection_id) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    values)
    admin_aws.store(cur, db, actor.scope, identifier, channel, credentials)
    if networks is not None:
        admin_networks.store(cur, actor.scope, identifier, networks)
    return dict(connection_id=identifier)


def resolve(cur, actor, body):
    connection_id = body.get("connection_id")
    cur.execute("SELECT connection_id FROM ixl_connections WHERE scope_id=%s AND connection_id=%s",
                (actor.scope, connection_id))
    if not cur.fetchone():
        raise Fault(404, "connection")
    return connection_id


def credential(cur, db, actor, body):
    actor.require("Admin")
    connection_id = resolve(cur, actor, body)
    kind, imported = body.get("kind"), body.get("material")
    require(isinstance(kind, str) and (kind in ("signature", "bearer", "outbound") or kind in connectors.CATALOG), "credential-kind")
    key, secret = random_id(), random_id()
    if kind == "signature":
        if imported:
            key = body.get("credential_id", "")
            require(re.fullmatch(r"[A-Za-z0-9_-]{1,96}", key)
                    and len(base64.b64decode(imported, validate=True)) == 32, "invalid-key")
            secret = imported
        else:
            secret = base64.b64encode(secrets.token_bytes(32)).decode()
    elif kind in connectors.CATALOG:
        require(type(imported) is str and imported, "invalid-token")
        try:
            secret = connectors.credentials(kind, imported, body.get("consumer"))
        except ValueError:
            raise Fault(422, "invalid-token") from None
    elif kind == "outbound":
        require(imported and re.fullmatch(r"[A-Za-z0-9._~+/=-]{1,2048}", imported), "invalid-token")
        secret = imported
    cur.execute("""INSERT INTO ixl_credentials(scope_id,connection_id,credential_id,kind,key_id,material)
                   VALUES(%s,%s,%s,%s,%s,%s)""", (actor.scope, connection_id, key, kind, db.key_id, db.seal(secret)))
    if imported and kind != "bearer":
        return {}
    return dict(secret=key+"."+secret if kind == "bearer" else secret, credential_id=key)


def valid_rule(rule, allowed, depth=0):
    require(type(rule) is dict and depth < 10, "invalid-filter")
    for group in ("and", "or"):
        if group in rule:
            require(len(rule) == 1 and type(rule[group]) is list and 0 < len(rule[group]) <= 100, "invalid-filter")
            for child in rule[group]:
                valid_rule(child, allowed, depth+1)
            return
    field, op = allowed.get(rule.get("field")), rule.get("op")
    require(field and not field.get("mapping") and op in ("eq", "in", "isNull", "gt", "gte", "lt", "lte"), "invalid-filter")
    if op == "isNull":
        require(type(rule.get("value", True)) is bool, "invalid-filter")
    else:
        if op not in ("in", "eq"):
            require(field["type"] in ("date", "datetime", "integer", "decimal"), "invalid-filter")
        values = rule["value"] if op == "in" else [rule["value"]]
        require(type(values) is list and 0 < len(values) <= 200, "invalid-filter")
        for i, value in enumerate(values):
            parsed = parse_field(field, value)
            require(parsed is not None, "invalid-filter")
            if field["type"] == "datetime":
                values[i] = parsed.isoformat(timespec="microseconds") + "Z"
        rule["value"] = values if op == "in" else values[0]


def permission(cur, db, actor, body):
    actor.require("Admin")
    conn = resolve(cur, actor, body)
    direction, op, key = body.get("direction"), body.get("operation"), body.get("object_key")
    ids = (actor.scope, conn, key, direction, op)
    if body.get("remove"):
        cur.execute("""DELETE FROM ixl_permissions WHERE scope_id=%s AND connection_id=%s AND object_key=%s
                    AND direction=%s AND operation=%s""", ids)
        return affected(cur)
    shape = Shape(Access(db).definition(key))
    outbound = direction == "outbound"
    require(op in ("create", "update", "delete", "export") if outbound
            else direction == "inbound" and op in shape.operations, "operation")
    allowed = shape.operations.get("read" if outbound else op, {}).get("fields", [])
    fields = names(body.get("fields"))
    require(set(fields).issubset(allowed), "fields")
    rule = body.get("record_filter")
    if direction == "inbound" and op == "read":
        require(owner_restricted(shape.fields.values(), rule), "partner-owner")
    if rule:
        valid_rule(rule, shape.fields)
    masks = masking.validate(body.get("masks", {}), fields if op == "read" else [])
    cur.execute("""INSERT INTO ixl_permissions(scope_id,connection_id,object_key,direction,operation,fields,record_filter,masks)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s) AS fresh ON DUPLICATE KEY UPDATE fields=fresh.fields,
                record_filter=fresh.record_filter,masks=fresh.masks""",
                (*ids, json.dumps(fields), json.dumps(rule) if rule else None, json.dumps(masks) if masks else None))
    return {}


def identity(cur, db, actor, body):
    actor.require("Designer")
    conn = resolve(cur, actor, body)
    access = Access(db)
    shape = Shape(access.definition(body["object_key"]))
    parts = body["identity_key"]
    require(type(parts) is list and len(parts) == len(shape.identity) and all(type(p) is str for p in parts), "identity")
    local = json.dumps(parts, ensure_ascii=False)
    Engine(db, access).local(shape.definition, actor.scope, conn, local)
    keys = ExternalKeys(db.sql(), actor.scope, conn)
    return dict(external_id=keys.external(shape.key, local, body["external_id"]))


def operate(cur, actor, action, body):
    if action == "revoke":
        actor.require("Admin")
        cur.execute("""UPDATE ixl_credentials SET revoked_at=UTC_TIMESTAMP(6),status='revoked' WHERE scope_id=%s
                       AND credential_id=%s AND status='active'""", (actor.scope, body["credential_id"]))
    elif action == "connectionState":
        actor.require("Admin")
        cur.execute("UPDATE ixl_connections SET status=%s WHERE scope_id=%s AND connection_id=%s",
                    ("active" if body.get("active") else "suspended", actor.scope, body["connection_id"]))
    elif action == "abandon":
        actor.require("Operator")
        require(body["reason"].strip() and len(body["reason"]) <= 200, "reason")
        cur.execute("""UPDATE ixl_deliveries SET status='abandoned',error_code=%s WHERE scope_id=%s AND delivery_id=%s
                       AND status IN ('failed','blocked','retry')""", (body["reason"], actor.scope, body["delivery_id"]))
    else:
        actor.require("Operator")
        days = settings(cur)["replay_days"]
        cur.execute("""UPDATE ixl_deliveries SET status='retry',next_attempt_at=UTC_TIMESTAMP(6),error_code=NULL
                       WHERE scope_id=%s AND delivery_id=%s AND status IN ('failed','blocked','accepted','abandoned','published')
                       AND created_at>=TIMESTAMPADD(DAY,%s,UTC_TIMESTAMP(6))""", (actor.scope, body["delivery_id"], -days))
    return affected(cur)
