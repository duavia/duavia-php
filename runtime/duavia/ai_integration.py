import json
import re

from .access import Access
from .admin_session import audit
from .ai_routes import permissions, scenarios
from .db import Fault
from .engine import Engine
from .partner_access import approved, audited_creation, availability, installer, review_ticket
from .partner_filter import resolver
from .shape import Shape, require


def plan(cur, db, actor, engine, body, path, endpoint):
    partner, access = body["partner"], body["access"]
    objects = body["objects"]
    require(access in ("own", "all") and type(objects) is list and 1 <= len(objects) <= 8, "ai-selection")
    destination = body.get("destination") or None
    require(bool(destination) == any(r["direction"] == "outbound" for obj in objects for r in obj["routes"]),
            "invalid-endpoint")
    prepared, reports, keys = [], [], set()
    installer(db, body)
    db.remove(path)
    for obj in objects:
        definition, spec = obj["definition"], obj["ownership"]
        shape = Shape(definition)
        require(shape.key not in keys and not shape.tenant and len(shape.tables) <= 8, "ai-selection")
        require(spec["mode"] == access, "partner-owner")
        keys.add(shape.key)
        availability(cur, actor, shape.key, partner)
        lookup = resolver(db, definition, partner, spec)
        preview = engine.plan(definition, lookup)
        shape = Shape(preview.pop("contract"))
        grants, mappings = permissions(shape, obj["routes"], preview.get("record_filter"), destination, obj["masks"])
        results, passed = scenarios(cur, db, actor, shape, grants, mappings, destination, obj["scenarios"])
        reports.append(dict(object_key=shape.key, **preview, grants=list(grants.values()), results=results, passed=passed))
        prepared.append(dict(definition=definition, ownership=spec, grants=list(grants.values()), mappings=list(mappings.values())))
    report = dict(partner=partner, destination=destination, endpoint=endpoint, objects=reports)
    if not all(item["passed"] for item in reports):
        return report
    report["ticket"] = review_ticket(db, actor, body, path, endpoint, partner=partner,
                                     ownership=access, destination=destination, objects=prepared)
    return report


def save_route(cur, scope, connection, item):
    stored = dict(paths=item["fields"], compiled=item["compiled"], transforms=item["transforms"])
    cur.execute("""INSERT INTO ixl_rest_mappings(scope_id,connection_id,object_key,direction,operation,method,path,
                fields,format,root) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,'json','')""",
                (scope, connection, item["object_key"], item["direction"], item["operation"],
                 item["method"], item["path"], json.dumps(stored)))


def activate(cur, db, actor, engine, body, path, endpoint, correlation):
    binding = approved(db, actor, body, path, endpoint)
    partner, destination, objects = binding["partner"], binding["destination"], binding["objects"]
    token = body.get("token")
    if destination:
        require(isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9._~+/=-]{1,2048}", token), "invalid-token")
    for item in objects:
        availability(cur, actor, item["definition"]["key"], partner)
    installer(db, body)
    db.remove(path)

    create = audited_creation(cur, db, actor, correlation, partner)
    connection = create("connection", dict(channel="https", connection_key=partner, destination=destination))
    if destination:
        create("credential", dict(**connection, kind="outbound", material=token))
    credential = create("credential", dict(**connection, kind="bearer"))
    for item in objects:
        definition = item["definition"]
        key = definition["key"]
        lookup = resolver(db, definition, partner, item["ownership"])
        engine.apply(definition, activation=db.sql(), resolve_filter=lookup)
        audit(cur, actor.scope, actor.login, "apply", key, correlation=correlation)
        for grant in item["grants"]:
            create("permission", dict(**connection, object_key=key, **grant))
        for mapping in item["mappings"]:
            save_route(cur, actor.scope, connection["connection_id"], mapping)
            audit(cur, actor.scope, actor.login, "restMapping", key, correlation=correlation,
                  changes=dict(after=dict(**connection, operation=mapping["operation"], direction=mapping["direction"])))
    return dict(**connection, **credential, partner=partner, endpoint=endpoint,
                objects=[obj["definition"]["key"] for obj in objects])


def provision(cur, db, actor, action, body, correlation):
    actor.require("Admin", True)
    path = "review-integration-" + actor.admin
    endpoint = db.config["apiOrigin"]
    engine = Engine(db, Access(db))
    try:
        if action == "integrationPlan":
            return plan(cur, db, actor, engine, body, path, endpoint)
        if action == "integrationApply":
            return activate(cur, db, actor, engine, body, path, endpoint, correlation)
        raise Fault(404, "action")
    finally:
        db.clear_migration()
