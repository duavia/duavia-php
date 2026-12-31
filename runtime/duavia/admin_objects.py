import json
import threading

from .access import Access
from .admin_roles import affected
from .capture import Capture
from .db import Fault
from .engine import Engine
from .shape import require

editor_lock = threading.Lock()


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
        definition = body["compiledObject"]
        persisted = json.loads(entry["draft"])
        if {k: v for k, v in definition.items() if k != "execution"} != {k: v for k, v in persisted.items() if k != "execution"}:
            raise Fault(409, "planChanged")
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
