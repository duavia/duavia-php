import json
import re
import threading

from .access import Access
from .admin_roles import affected
from .capture import Capture
from .db import Fault
from .engine import Engine
from .shape import require

editor_lock = threading.Lock()


def designer(cur, db, actor, body):
    actor.require("Designer", True)
    cur.execute("SELECT draft,definition,status FROM ixl_objects WHERE object_key=%s", (body.get("object_key"),))
    entry = cur.fetchone() or {}
    cur.execute("SELECT object_key,definition FROM ixl_objects WHERE definition IS NOT NULL")
    references = [dict(key=r["object_key"], table=json.loads(r["definition"])["root"]) for r in cur.fetchall()]
    return dict(catalog=db.metadata(), entry=entry, references=references)


def draft(cur, actor, body):
    actor.require("Designer", True)
    definition, key = body.get("definition"), body.get("object_key")
    require(isinstance(definition, dict) and key == definition.get("key")
            and re.fullmatch(r"[a-z][a-z0-9_]{0,37}", key), "object-key")
    require(type(definition.get("label")) is str and 0 < len(definition["label"]) <= 160, "invalid-label")
    cur.execute("""INSERT INTO ixl_objects(object_key,label,draft) VALUES(%s,%s,%s) AS fresh
                   ON DUPLICATE KEY UPDATE draft=fresh.draft,
                   label=IF(ixl_objects.definition IS NULL,fresh.label,ixl_objects.label)""",
                (key, definition["label"], json.dumps(definition)))
    return {}


def migration(cur, db, actor, action, body):
    actor.require("Admin", True)
    try:
        db.migration(body["user"], body["password"])
        engine = Engine(db, Access(db))
        if action == "refreshSchema":
            metadata = engine.discover()
            db.set_metadata(metadata)
            return metadata
        key = body["object_key"]
        cur.execute("SELECT draft FROM ixl_objects WHERE object_key=%s AND draft IS NOT NULL", (key,))
        entry = cur.fetchone()
        if not entry:
            raise Fault(409, "draft")
        definition = json.loads(entry["draft"])
        if action == "plan":
            preview = engine.plan(definition)
            checked = dict(source=definition, preview=preview, admin=actor.admin)
            db.save("review-" + key, db.seal(json.dumps(checked, default=str)))
            return preview
        path = "review-" + key
        if not db.exists(path) or body.get("confirmed") is not True:
            raise Fault(409, "review-required")
        checked = json.loads(db.open(db.read(path)))
        if checked != dict(source=definition, preview=body.get("plan"), admin=actor.admin):
            raise Fault(409, "planChanged")
        engine.apply(definition)
        db.remove(path)
        return {}
    finally:
        db.clear_migration()


def object_state(cur, actor, body):
    actor.require("Operator", True)
    key = body["object_key"]
    cur.execute("""SELECT status FROM ixl_ddl_steps WHERE object_key=%s ORDER BY started_at DESC,step_no DESC LIMIT 1""", (key,))
    row = cur.fetchone()
    if row and row["status"] != "applied":
        raise Fault(409, "incomplete-ddl")
    cur.execute("""UPDATE ixl_objects SET status=%s WHERE object_key=%s AND definition IS NOT NULL
                   AND status IN ('paused','active')""", ("active" if body.get("active") else "paused", key))
    return affected(cur)


def control(db, actor, action, body):
    actor.require("Operator", True)
    require(body.get("confirmed") is True, "confirm")
    if action == "reconcile":
        Capture(db).reconcile()
    else:
        db.pause(action == "pause")
    return {}
