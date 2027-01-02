import json
import re
import uuid
from .db import ROOT, Fault
from .mysql_catalog import rows, execute
from .mysql_install import legacy_schema, legacy_tables, verify_legacy
from .shape import quote, require

JOURNAL = "ixl_ddl_steps"
MASKS = "ALTER TABLE ixl_permissions ADD COLUMN masks JSON"


def definitions(version=80400):
    objects = {}
    files = ("schema.sql", "admin.sql", "cdc.sql", "business_logic.sql", "reconciliation.sql", "source_cdc.sql")
    for file in (("legacy.sql",) if version < 80000 else files):
        try:
            sql_text = (ROOT / "sql" / file).read_text()
        except (OSError, UnicodeError) as exc:
            raise Fault(503, "migration-files") from exc
        for sql in sql_text.split(";"):
            text = sql.strip()
            if version < 80000:
                text = legacy_schema(text, version)
            elif version < 80017:
                text = text.replace("utf8mb4_0900_bin", "utf8mb4_bin")
            if text:
                match = re.match(r"CREATE (TABLE|TRIGGER) (ixl_[a-z0-9_]+)", text)
                require(match, "migration-syntax")
                objects[match[2]] = text
    return {JOURNAL: objects.pop(JOURNAL), **objects}


def definition(db, key, trigger):
    if trigger:
        active = rows(db, """SELECT ACTION_STATEMENT AS statement_body FROM information_schema.TRIGGERS
                            WHERE TRIGGER_SCHEMA=DATABASE() AND TRIGGER_NAME=%s""", key)
        return active[0]["statement_body"] if active else None
    if getattr(db, "mysql_version", 80400) >= 80000 and not rows(db, """SELECT TABLE_NAME FROM information_schema.TABLES
                      WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s AND TABLE_TYPE='BASE TABLE'""", key):
        return None
    ddl = rows(db, "SHOW CREATE TABLE " + quote(key))[0]["Create Table"]
    return re.sub(" AUTO_INCREMENT=[0-9]+", "", ddl)


def columns(sql):
    body = sql[sql.index("(") + 1:sql.rindex(")")]
    depth = 0
    current = ""
    for char in body + ",":
        if char == "," and not depth:
            key = current.split()[0].split("(")[0].strip(chr(96))
            if key not in {"PRIMARY", "INDEX", "FOREIGN", "CHECK", "UNIQUE"}:
                yield key
            current = ""
            continue
        depth += int(char == "(") - int(char == ")")
        current += char


class Baseline:
    def __init__(self, db, server, remove=False):
        self.db = db
        self.sql = db.install()
        self.source = {"database": db.config["database"], "uuid": server["source_uuid"]}
        self.steps = []
        self.pending = json.loads(db.open(db.read("install-step"))) if db.exists("install-step") else {}
        version = db.config["mysqlVersion"]
        self.legacy = db.config["legacyMysql"]
        expected = definitions(version)
        tables = legacy_tables(self.sql) if self.legacy else {r["TABLE_NAME"] for r in rows(self.sql, """
            SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_TYPE='BASE TABLE'
        """) if r["TABLE_NAME"].lower().startswith("ixl_")}
        for key in sorted(tables - expected.keys()):
            raise Fault(409, "unmanaged-table-" + key)
        managed = {}
        if JOURNAL in tables:
            if not db.ready() and not db.exists("install-source"):
                raise Fault(409, "unmanaged-journal")
            if db.exists("install-source"):
                require(json.loads(db.open(db.read("install-source"))) == self.source, "source-changed")
            for r in rows(self.sql, """SELECT object_name,previous_ddl,desired_ddl,installed_ddl,status FROM ixl_ddl_steps
                           WHERE object_key IS NULL ORDER BY started_at,step_no"""):
                managed[r["object_name"]] = r
        for key, ddl in expected.items():
            trigger = ddl.startswith("CREATE TRIGGER")
            if remove and not trigger:
                continue
            existing = None if self.legacy and key not in tables else definition(self.sql, key, trigger)
            state = managed.get(key)
            if existing is None:
                if not remove:
                    if state and state["status"] == "applied" and not trigger:
                        raise Fault(409, "restore-required-" + key)
                    self.steps.append((key, ddl, None, False))
                continue
            if state and state["status"] == "applied":
                if not self.legacy and key == "ixl_permissions" and state["installed_ddl"] == existing and not remove and (
                        state["desired_ddl"] == ddl.replace("record_filter JSON,masks JSON,", "record_filter JSON,")):
                    self.steps.append((key, ddl, existing, False))
                    continue
                if state["installed_ddl"] != existing or state["desired_ddl"] != ddl:
                    raise Fault(409, "definition-changed-" + key)
            elif self.pending == dict(self.source, key=key, ddl=ddl):
                if not self.legacy and key == "ixl_permissions" and state and state["previous_ddl"] == existing:
                    self.steps.append((key, ddl, existing, False))
                    continue
                self.verify(key, ddl, existing)
                self.steps.append((key, ddl, existing, True))
            else:
                raise Fault(409, "unmanaged-object-" + key)
            if remove:
                self.steps.append((key, "DROP TRIGGER " + quote(key), existing, False))

    def verify(self, key, sql, observed):
        if sql.startswith("DROP"):
            require(observed is None, "trigger-removal-" + key)
        elif sql.startswith("CREATE TRIGGER"):
            require(observed and sql.endswith(observed), "trigger-definition-" + key)
        elif self.legacy:
            verify_legacy(self.sql, key, observed, list(columns(sql)))
        else:
            actual = rows(self.sql, """SELECT COLUMN_NAME FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION""", key)
            require(observed and "ENGINE=InnoDB" in observed
                    and [r["COLUMN_NAME"] for r in actual] == list(columns(sql)), "table-definition-" + key)

    def plan(self):
        return dict(self.source, ddl=[self.statement(*step[:3]) for step in self.steps if not step[3]],
                    recovered=[key for key, _, _, done in self.steps if done])

    @staticmethod
    def statement(key, ddl, prior):
        return MASKS if key == "ixl_permissions" and prior else ddl

    def begin(self, plan_id, index, key, ddl, prior):
        execute(self.sql, """INSERT INTO ixl_ddl_steps(plan_id,step_no,object_name,previous_ddl,desired_ddl,status,started_at)
            VALUES(%s,%s,%s,%s,%s,'running',UTC_TIMESTAMP(6))""", plan_id, index, key, prior, ddl)

    def run(self):
        plan = str(uuid.uuid4())
        self.db.save("install-source", self.db.seal(json.dumps(self.source)))
        for index, (key, ddl, prior, done) in enumerate(self.steps, 1):
            self.db.save("install-step", self.db.seal(json.dumps(dict(self.source, key=key, ddl=ddl))))
            if key != JOURNAL:
                self.begin(plan, index, key, ddl, prior)
            try:
                if not done:
                    execute(self.sql, self.statement(key, ddl, prior))
                if key == JOURNAL:
                    self.begin(plan, index, key, ddl, prior)
                observed = definition(self.sql, key, not ddl.startswith("CREATE TABLE"))
                self.verify(key, ddl, observed)
                status = "removed" if ddl.startswith("DROP") else "applied"
                execute(self.sql, """UPDATE ixl_ddl_steps SET status=%s,installed_ddl=%s,finished_at=UTC_TIMESTAMP(6)
                    WHERE plan_id=%s AND step_no=%s""", status, observed, plan, index)
                self.db.remove("install-step")
            except Exception as error:
                if key != JOURNAL and self.sql.open:
                    execute(self.sql, """UPDATE ixl_ddl_steps SET status='failed',finished_at=UTC_TIMESTAMP(6),error_code=%s
                        WHERE plan_id=%s AND step_no=%s""", type(error).__name__, plan, index)
                raise Fault(409, "ddl-failed-" + key) from error
