import json
import re
import time

from pymysql.err import MySQLError

from . import admin_integrations as links
from .access import Access
from .admin_audit import snapshot
from .admin_session import audit, random_id
from .db import Fault
from .engine import Engine
from .partner_filter import resolver
from .shape import Shape, require


def read_fields(definition, key):
    require(isinstance(definition, dict) and definition.get("key") == key, "partner-invalid")
    shape = Shape(definition)
    fields = [k for k, field in shape.fields.items() if field.get("internal") is not True]
    require(shape.operations == {"read": {"fields": fields}} and len(fields) > 1 and fields[0] == "id"
            and not shape.tenant and len(shape.tables) <= 8 and not definition.get("writesConfirmed"),
            "partner-read-only")
    for field in shape.fields.values():
        require(field.get("readOnly") is True and "target" not in field and "calc" not in field
                and (field["key"] == "id" or "mapping" not in field), "partner-read-only")
    return fields


def availability(cur, actor, key, partner):
    require(isinstance(partner, str) and 1 <= len(partner) <= 96 and partner.strip() == partner
            and partner.isprintable(), "partner-invalid")
    cur.execute("SELECT status FROM ixl_scopes WHERE scope_id=%s", (actor.scope,))
    scope = cur.fetchone()
    if not scope or scope["status"] != "active":
        raise Fault(403, "permission")
    cur.execute("SELECT connection_id FROM ixl_connections WHERE scope_id=%s AND connection_key=%s",
                (actor.scope, partner))
    if cur.fetchone():
        raise Fault(409, "partner-exists")
    cur.execute("SELECT status,draft,definition FROM ixl_objects WHERE object_key=%s", (key,))
    row = cur.fetchone()
    if row and row != dict(status="paused", draft=None, definition=None):
        raise Fault(409, "partner-changed")


def installer(db, body):
    login, password = body.get("user"), body.get("password")
    require(isinstance(login, str) and login and isinstance(password, str) and password, "partner-install")
    try:
        db.migration(login, password)
    except MySQLError:
        raise Fault(422, "partner-install") from None


def review_ticket(db, actor, body, path, endpoint, **details):
    nonce = random_id()
    binding = dict(nonce=nonce, admin=actor.admin, scope=actor.scope, endpoint=endpoint,
                   expires=time.time() + 600, **details)
    db.save(path, db.seal(json.dumps(binding)))
    return db.seal(json.dumps(["partner", nonce, body["user"]]))


def review(cur, db, actor, engine, body, key, path, endpoint):
    partner, definition = body["partner"], body["compiledObject"]
    fields = read_fields(definition, key)
    availability(cur, actor, key, partner)
    spec = body.get("ownership")
    resolve_filter = resolver(db, definition, partner, spec)
    installer(db, body)
    preview = engine.plan(definition, resolve_filter)
    rule = preview.get("record_filter")
    ownership = dict(spec, value=str(rule["value"])) if rule else spec
    ticket = review_ticket(db, actor, body, path, endpoint, partner=partner, definition=definition, ownership=spec, rule=rule)
    return dict(ticket=ticket, partner=partner, object_key=key, fields=fields, ownership=ownership, endpoint=endpoint,
                ddl=preview["ddl"], dependencies=preview["dependencies"], cost=preview["cost"])


def approved(db, actor, body, path, endpoint):
    if body.get("confirmed") is not True:
        raise Fault(409, "review-required")
    if not db.exists(path):
        raise Fault(409, "partner-expired")
    binding = json.loads(db.open(db.read(path)))
    if binding["expires"] <= time.time() or "ownership" not in binding:
        db.remove(path)
        raise Fault(409, "partner-expired")
    ticket = body.get("ticket")
    if not isinstance(ticket, str) or (binding["admin"], binding["scope"], binding["endpoint"]) != (
            actor.admin, actor.scope, endpoint):
        raise Fault(409, "partner-changed")
    try:
        identity = db.open(ticket)
    except Fault:
        raise Fault(409, "partner-changed") from None
    if identity != json.dumps(["partner", binding["nonce"], body.get("user")]):
        raise Fault(409, "partner-changed")
    return binding


def audited_creation(cur, db, actor, correlation, key):
    def create(action, data):
        result = getattr(links, action)(cur, db, actor, data)
        ids = {k: result[k] for k in ("connection_id", "credential_id") if k in result}
        after = snapshot(cur, db, actor, action, {**data, **ids})
        audit(cur, actor.scope, actor.login, action, data.get("object_key", key), correlation=correlation,
              changes={"after": after, **ids})
        return result
    return create


def grant(cur, db, actor, partner, key, fields, rule, correlation):
    create = audited_creation(cur, db, actor, correlation, key)
    connection = create("connection", dict(channel="https", connection_key=partner))
    token = create("credential", dict(**connection, kind="bearer"))
    create("permission", dict(**connection, object_key=key, direction="inbound", operation="read", fields=fields,
                              record_filter=rule))
    return {**connection, **token}


def provision(cur, db, actor, action, body, correlation):
    actor.require("Admin", True)
    key = body.get("object_key")
    require(isinstance(key, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,37}", key), "object-key")
    path = "review-partner-" + key
    endpoint = db.config["apiOrigin"] + "/api/objects/" + key
    engine = Engine(db, Access(db))
    try:
        if action == "partnerPlan":
            return review(cur, db, actor, engine, body, key, path, endpoint)
        binding = approved(db, actor, body, path, endpoint)
        partner, definition = binding["partner"], binding["definition"]
        fields = read_fields(definition, key)
        availability(cur, actor, key, partner)
        resolve_filter = resolver(db, definition, partner, binding["ownership"])
        installer(db, body)
        db.remove(path)
        try:
            engine.apply(definition, activation=db.sql(), resolve_filter=resolve_filter)
            result = grant(cur, db, actor, partner, key, fields, binding["rule"], correlation)
        except Fault as exc:
            if exc.code == "partner-owner":
                raise
            if exc.code in ("review-required", "partner-changed"):
                raise Fault(409, "partner-changed") from None
            raise Fault(409, "partner-retry") from None
        except MySQLError:
            raise Fault(409, "partner-retry") from None
        return dict(**result, partner=partner, object_key=key, endpoint=endpoint)
    finally:
        db.clear_migration()
