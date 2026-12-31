import json
import uuid
from .db import Fault
from .shape import quote, require
from .mysql_catalog import execute, rows


def matches_trigger(db, name, statement):
    if not statement.startswith("CREATE TRIGGER "):
        return False
    installed = rows(db, "SHOW CREATE TRIGGER " + quote(name))[0]["SQL Original Statement"]
    return installed.endswith(statement.removeprefix("CREATE "))


class Migration:
    def __init__(self, catalog, key, desired):
        self.catalog, self.db, self.key = catalog, catalog.db, key
        self.desired, self.changes = desired, []
        journal = {}
        for step in rows(self.db, """
            SELECT object_name,desired_ddl,installed_ddl,status FROM ixl_ddl_steps
            WHERE object_key=%s ORDER BY started_at,step_no
        """, key):
            journal[step["object_name"]] = step
        for obj in dict.fromkeys([*desired, *journal]):
            state, ddl, active = journal.get(obj), desired.get(obj), catalog.installed.get(obj)
            if active is not None:
                require(state, "object-already-exists-" + obj)
                done = state["status"] == "applied"
                previous = state["desired_ddl"]
                if done:
                    require(active == state["installed_ddl"], "definition-changed-" + obj)
                else:
                    require(active == state["installed_ddl"] or matches_trigger(self.db, obj, previous),
                            "incomplete-ddl-" + obj)
                if done and previous == ddl:
                    continue
                if obj.startswith(f"ixl_cap_{key}_"):
                    self.changes.append((obj, previous, "DROP TRIGGER " + quote(obj)))
            if ddl:
                self.changes.append((obj, state["desired_ddl"] if active is not None else None, ddl))

    def preview(self, s, external=False):
        costs = []
        for r in (() if external else s.links.values()):
            group = ",".join(quote(k) for k in r.left)
            not_null = " AND ".join(quote(k) + " IS NOT NULL" for k in r.left)
            count = rows(self.db, "SELECT COUNT(*) AS fanout FROM " + quote(r.parent)
                         + " WHERE " + not_null + " GROUP BY " + group + " ORDER BY fanout DESC LIMIT 1")
            costs.append({"source": r.table, "fanout": count[0]["fanout"] if count else 0})
        return {"ddl": [sql for _, _, sql in self.changes], "dependencies": s.tables,
                "cost": costs, "contract": s.definition}

    def run(self):
        plan = str(uuid.uuid4())
        installed = self.catalog.installed.copy()
        for index, (obj, before, sql) in enumerate(self.changes, 1):
            execute(self.db, """
                INSERT INTO ixl_ddl_steps(plan_id,step_no,object_key,object_name,previous_ddl,desired_ddl,
                installed_ddl,status,started_at) VALUES(%s,%s,%s,%s,%s,%s,%s,'running',UTC_TIMESTAMP(6))
            """, plan, index, self.key, obj, before, sql, installed.get(obj))
            self.db.commit()
            try:
                execute(self.db, sql)
                trigger = obj.startswith("ixl_cap_")
                if trigger:
                    query = """SELECT ACTION_STATEMENT AS ddl FROM information_schema.TRIGGERS
                               WHERE TRIGGER_SCHEMA=DATABASE() AND TRIGGER_NAME=%s"""
                else:
                    query = """SELECT VIEW_DEFINITION AS ddl FROM information_schema.VIEWS
                               WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s"""
                current = rows(self.db, query, obj)
                drop = sql.startswith("DROP")
                require(not current if drop else len(current) == 1 and current[0]["ddl"], "verification-" + obj)
                installed[obj] = None if drop else current[0]["ddl"]
                if trigger and not drop:
                    require(matches_trigger(self.db, obj, sql), "trigger-definition-" + obj)
                execute(self.db, """
                    UPDATE ixl_ddl_steps SET status='applied',finished_at=UTC_TIMESTAMP(6),installed_ddl=%s
                    WHERE plan_id=%s AND step_no=%s
                """, installed[obj], plan, index)
                self.db.commit()
            except Exception as error:
                self.db.rollback()
                execute(self.db, """
                    UPDATE ixl_ddl_steps SET status='failed',finished_at=UTC_TIMESTAMP(6),error_code=%s
                    WHERE plan_id=%s AND step_no=%s
                """, type(error).__name__, plan, index)
                self.db.commit()
                raise Fault(409, "ddl-failed-" + obj) from error

    def apply(self, shape=None, initialize=None, activation=None):
        if activation is None:
            execute(self.db, """INSERT INTO ixl_objects(object_key,status) VALUES(%s,'paused')
                                 ON DUPLICATE KEY UPDATE status='paused'""", self.key)
        else:
            state = rows(self.db, "SELECT status,draft,definition FROM ixl_objects WHERE object_key=%s", self.key)
            if not state:
                execute(self.db, "INSERT INTO ixl_objects(object_key,status) VALUES(%s,'paused')", self.key)
            elif state[0] != dict(status="paused", draft=None, definition=None):
                raise Fault(409, "partner-changed")
        self.db.commit()
        self.run()
        if shape is None:
            return
        self.db.begin()
        try:
            if initialize:
                initialize(self.db, shape)
            execute(self.db, "DELETE FROM ixl_dependencies WHERE object_key=%s", self.key)
            for table in shape.tables:
                execute(self.db, """INSERT INTO ixl_dependencies(object_key,path_key,source_table)
                                    VALUES(%s,%s,%s)""", self.key, table, table)
            guard = ""
            if activation is not None:
                self.db.commit()
                guard = " AND status='paused' AND draft IS NULL AND definition IS NULL"
            updated, _ = execute(activation if activation is not None else self.db, """
                UPDATE ixl_objects SET label=%s,definition=%s,plan=%s,draft=NULL,status='active'
                WHERE object_key=%s""" + guard, shape.definition.get("label", self.key),
                json.dumps(shape.definition), json.dumps(self.desired), self.key)
            if guard and not updated:
                raise Fault(409, "partner-changed")
            if activation is None:
                self.db.commit()
        except Exception:
            self.db.rollback()
            raise
