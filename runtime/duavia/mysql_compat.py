from datetime import datetime, timezone
import re
from .db import Fault


_INBOX = ("created_at", "updated_at", "next_attempt_at")
_TIMES = {name: ("created_at",) for name in (
    "outbox", "initial_exports", "exports", "export_items", "admins", "audit", "cdc_history", "business_reviews")}
_TIMES.update(inbox=_INBOX, deliveries=_INBOX, credentials=("valid_from",), causality=("applied_at",),
              objects=("updated_at",), cdc_offsets=("updated_at",), source_cdc=("updated_at",),
              reconciliations=("created_at", "updated_at"))
_INSERT = re.compile(r"INSERT\s+INTO\s+ixl_(\w+)\s*\(([^)]+)\)\s*(VALUES\s*\(|SELECT\s+)", re.I)
_UPDATE = re.compile(r"(UPDATE\s+ixl_(\w+)\s+SET\s+)", re.I)
_ALIAS = re.compile(r"\s+AS\s+(\w+)\s+ON\s+DUPLICATE\s+KEY\s+UPDATE\s+", re.I)
_DUP = " ON DUPLICATE KEY UPDATE "
_KEYS = {"permissions": 5, "preferences": 3, "settings": 1, "source_rows": 3, "objects": 1}


def placeholders(sql, args):
    parts = sql.split("%s")
    if len(parts) != len(args) + 1:
        raise Fault(503, "parameter-count")
    values = []

    def bind(arg):
        if isinstance(arg, (tuple, list)):
            return "(" + ",".join(bind(v) for v in arg) + ")"
        values.append(arg)
        return "?"

    return parts[0] + "".join(bind(arg) + suffix for arg, suffix in zip(args, parts[1:])), values


def timestamp(sql, clock):
    insert = _INSERT.match(sql)
    if insert:
        table, cols, form = insert.groups()
        columns = [c.strip() for c in cols.split(",")]
        missing = [c for c in _TIMES.get(table, ()) if c not in columns]
        if missing:
            sql = (f"INSERT INTO ixl_{table}(" + ",".join(missing + columns) + ") " + form
                   + (clock + ",") * len(missing) + sql[insert.end():])
        if _DUP in sql and "updated_at" in _TIMES.get(table, ()) and table != "inbox":
            sql += ",updated_at=" + clock
    update = _UPDATE.match(sql)
    if update and "updated_at" in _TIMES.get(update[2], ()):
        sql = update[1] + "updated_at=" + clock + "," + sql[update.end():]
    return sql


def translate(sql, version):
    sql = sql.strip()
    alias = _ALIAS.search(sql)
    if alias:
        suffix = re.sub(r"\b" + alias[1] + r"\.(\w+)", r"VALUES(\1)", sql[alias.end():])
        sql = sql[:alias.start()] + _DUP + suffix
    if version >= 80000:
        return sql
    clock = datetime.now(timezone.utc).strftime("'%Y-%m-%d %H:%M:%S'") if version < 40103 else "UTC_TIMESTAMP()"
    sql = timestamp(sql, clock)
    sql = re.sub(r"FOR UPDATE(?: OF \w+)? SKIP LOCKED", "FOR UPDATE", sql)
    sql = sql.replace("FOR SHARE", "LOCK IN SHARE MODE")
    sql = re.sub(r"TIMESTAMPADD\((\w+),(%s|\d+),UTC_TIMESTAMP\(6\)\)", r"DATE_ADD(UTC_TIMESTAMP(6),INTERVAL \2 \1)", sql)
    sql = sql.replace("UTC_TIMESTAMP(6)", clock)
    if version < 40100:
        sql = sql.replace("UNIX_TIMESTAMP() DIV 60", "FLOOR(UNIX_TIMESTAMP()/60)")
        sql = sql.replace("blocked=FALSE", "blocked=0").replace("blocked=TRUE", "blocked=1")
    return sql


def old_insert(sql, args):
    insert, update = sql.split(_DUP, 1)
    match = _INSERT.match(insert)
    if not match:
        raise Fault(503, "unsupported-upsert")
    table = match[1]
    count = insert.count("%s")
    values = tuple(args[:count])
    if table in ("scopes", "inbox"):
        return insert, values, None
    if table == "causality":
        where = "scope_id=%s AND root_event_id=%s AND object_key=%s AND logical_identity=MD5(%s)"
        parameters = tuple(args[count:]) + values[:4]
    elif table == "source_cdc":
        where = "slot=1"
        update = re.sub(r"VALUES\(\w+\)", "%s", update)
        parameters = values
    else:
        size = _KEYS[table]
        cols = [col.strip() for col in match[2].split(",") if col.strip() not in _TIMES.get(table, ())]
        where = " AND ".join(col + "=%s" for col in cols[:size])
        update = re.sub(r"VALUES\(\w+\)", "%s", update)
        parameters = values[size:] + values[:size]
    return insert, values, (f"UPDATE ixl_{table} SET {update} WHERE {where}", parameters)


def adapt(sql, args, version):
    sql = translate(sql, version)
    if version < 40100 and _DUP in sql:
        return old_insert(sql, args)
    return sql, args, False
