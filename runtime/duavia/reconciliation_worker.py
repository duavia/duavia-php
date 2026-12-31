import json

from pymysql.err import IntegrityError

from .access import Access
from .db import Fault
from .engine import Engine
from .events import publish
from .inbox import document, valid_id
from .reconciliation_partner import contract, LIMIT, page
from .shape import require


def store(cur, db, run, fields, records):
    staged = []
    for item in records:
        alias = valid_id(document(item).get("id"), 160)
        row = {field: item[field] for field in fields.intersection(item)}
        require(all(value is None or type(value) in (str, int, float, bool) for value in row.values()), "partner-response")
        payload = db.seal(json.dumps(row, ensure_ascii=False, allow_nan=False))
        staged.append((run["run_id"], alias, payload))
    if staged:
        try:
            cur.executemany("""INSERT INTO ixl_reconciliation_rows(run_id,external_id,payload,reason)
                               VALUES(%s,%s,%s,'localMissing')""", staged)
        except IntegrityError as error:
            if error.args[0] != 1062:
                raise
            raise Fault(422, "partner-duplicate") from None
    run["partner_count"] += len(staged)


def compare(cur, db, run, fields, records):
    if not records:
        return
    key = run["run_id"]
    aliases = tuple(row["id"] for row in records)
    cur.execute("""SELECT external_id,payload FROM ixl_reconciliation_rows
                   WHERE run_id=%s AND external_id IN %s""", (key, aliases))
    copies = {r["external_id"]: r["payload"] for r in cur.fetchall()}
    missing, equal, changed = [], [], []
    for item in records:
        alias = item["id"]
        if alias not in copies:
            missing.append((key, alias))
            continue
        remote = json.loads(db.open(copies[alias]))
        differences = sorted(field for field in fields if field not in remote or field not in item
                             or type(remote[field]) is not type(item[field]) or remote[field] != item[field])
        if differences:
            changed.append((json.dumps(differences), key, alias))
        else:
            equal.append(alias)
    if missing:
        cur.executemany("""INSERT INTO ixl_reconciliation_rows(run_id,external_id,reason)
                           VALUES(%s,%s,'partnerMissing')""", missing)
    if equal:
        cur.execute("DELETE FROM ixl_reconciliation_rows WHERE run_id=%s AND external_id IN %s", (key, tuple(equal)))
    if changed:
        cur.executemany("""UPDATE ixl_reconciliation_rows SET payload=NULL,reason='different',changed_fields=%s
                           WHERE run_id=%s AND external_id=%s""", changed)
    run["equal_count"] += len(equal)
    run["changed_count"] += len(changed)
    run["local_count"] += len(records)


def step(db, cur, run):
    key, scope, connection = run["run_id"], run["scope_id"], run["connection_id"]
    version, base, definition, fields, rules = contract(cur, db, scope, connection, run["object_key"])
    require(version == run["contract"], "reconciliation-changed")
    cursor = json.loads(db.open(run["cursor_data"])) if run["cursor_data"] else None
    if run["status"] == "partner":
        records, after = page(cur, db, run, base, cursor)
        store(cur, db, run, fields, records)
        status = "local" if after is None else "partner"
    else:
        batch = Engine(db, Access(db)).page(definition, scope, connection, "read", fields, rules, None, cursor, LIMIT)
        compare(cur, db, run, fields, batch["items"])
        after = batch["next"]
        status = "completed" if after is None else "local"
        if status == "completed":
            cur.execute("UPDATE ixl_reconciliation_rows SET payload=NULL WHERE run_id=%s AND payload IS NOT NULL", (key,))
    resume = db.seal(json.dumps(after)) if after is not None else None
    cur.execute("""UPDATE ixl_reconciliations SET status=%s,cursor_data=%s,revision=revision+1,
                   partner_count=%s,local_count=%s,equal_count=%s,changed_count=%s WHERE run_id=%s""",
                (status, resume, run["partner_count"], run["local_count"], run["equal_count"], run["changed_count"], key))


def process(db):
    if db.status().get("disk") == "critical":
        return
    run = None
    try:
        with db.sql().cursor() as cur:
            cur.execute("""SELECT run_id FROM ixl_reconciliations WHERE status IN ('partner','local')
                           ORDER BY updated_at,run_id LIMIT 1""")
            task = cur.fetchone()
        if not task:
            return
        with db.tx() as conn, conn.cursor() as cur:
            cur.execute("""SELECT * FROM ixl_reconciliations WHERE run_id=%s AND status IN ('partner','local')
                           FOR UPDATE SKIP LOCKED""", (task["run_id"],))
            run = cur.fetchone()
            if not run:
                return
            step(db, cur, run)
    except Exception as error:
        if not run:
            raise
        issue = error.code if isinstance(error, Fault) else "unavailable"
        with db.tx() as conn, conn.cursor() as cur:
            cur.execute("""UPDATE ixl_reconciliations SET status='failed',issue=%s,cursor_data=NULL
                           WHERE run_id=%s AND revision=%s""", (issue[:96], run["run_id"], run["revision"]))
            if cur.rowcount:
                cur.execute("DELETE FROM ixl_reconciliation_rows WHERE run_id=%s", (run["run_id"],))
        if not isinstance(error, Fault):
            publish(run["scope_id"])
            raise
    publish(run["scope_id"])
