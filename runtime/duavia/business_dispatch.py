import json
from contextlib import closing
from importlib.metadata import entry_points

from .business_http import send
from .db import Fault
from .mysql_catalog import execute, rows
from .shape import name, require


def plugins():
    return entry_points(group="duavia.business")


def route(conn, scope, key, op, request):
    found = rows(conn, """SELECT r.mode,r.target,r.token,r.route_id,a.status,a.before_data,a.route_id AS reviewed
                  FROM ixl_inbox i LEFT JOIN ixl_business_routes r USING(scope_id,object_key,operation)
                  LEFT JOIN ixl_business_reviews a USING(scope_id,request_id)
                  WHERE i.request_id=%s AND i.scope_id=%s AND i.object_key=%s AND i.operation=%s FOR SHARE""",
                 request, scope, key, op)
    if not found:
        raise Fault(409, "business-request")
    setting = found[0]
    if setting["status"]:
        if setting["status"] == "rejected":
            raise Fault(403, "business-rejected")
        if setting["route_id"] != setting["reviewed"]:
            raise Fault(409, "business-route-changed")
        setting["before"] = json.loads(setting["before_data"])
    return setting if setting["mode"] else {"mode": "sql"}


def defer(conn, setting, scope, request, before):
    manual = setting["mode"] == "manual"
    if not manual and setting["mode"] != "rest":
        return False
    if setting.get("status"):
        if manual and (setting["status"] != "approved" or setting["before"] != before):
            raise Fault(409, "business-review-changed")
        return False
    execute(conn, """INSERT INTO ixl_business_reviews(request_id,scope_id,route_id,status,before_data)
            VALUES(%s,%s,%s,%s,%s)""", request, scope, setting["route_id"],
            "pending" if manual else "dispatch", json.dumps(before))
    changed = execute(conn, """UPDATE ixl_inbox SET status='pending',lease_id=NULL,lease_until=NULL,
              next_attempt_at=IF(%s,NULL,UTC_TIMESTAMP(6)),attempt_no=IF(%s,0,attempt_no)
              WHERE request_id=%s AND scope_id=%s AND status='processing'""", manual, manual, request, scope)[0]
    if changed != 1:
        raise Fault(409, "business-request")
    return True


def procedure(dml, target, payload):
    source = dml.source
    routine = ".".join(dml.quote(name(part)) for part in target.split("."))
    args = (json.dumps(payload, ensure_ascii=False),)
    with closing((source.conn if source else dml.db).cursor()) as cur:
        if source and source.oracle:
            output = cur.var(str, size=1024)
            cur.callproc(routine, [args[0], output])
            return output.getvalue()
        if source and source.pg:
            cur.execute(f"CALL {routine}(%s,NULL)", args)
        elif source and source.mssql:
            cur.execute(f"SET NOCOUNT ON; DECLARE @k nvarchar(1024); EXEC {routine} ?,@k OUTPUT; SELECT @k", args)
            while cur.description is None and cur.nextset():
                pass
        else:
            require(not source or source.mysql, "business-procedure")
            cur.execute("SET @ixl_local_id=NULL")
            sql = f"CALL {routine}(%s,@ixl_local_id)"
            if source:
                source.execute(cur, sql, args)
            else:
                cur.execute(sql, args)
            while cur.nextset():
                pass
            cur.execute("SELECT @ixl_local_id AS local_id")
        row = cur.fetchone()
        require(row is not None, "business-procedure")
        return row["local_id"] if isinstance(row, dict) else row[0]


def plugin(dml, target, payload):
    matches = [item for item in plugins() if item.name == target]
    require(len(matches) == 1, "business-plugin")
    try:
        return matches[0].load()(dml.source.conn if dml.source else dml.db, payload)
    except Fault:
        raise
    except Exception as error:
        raise Fault(422, "business-plugin-failed") from error


def apply(dml, db, setting, local, payload):
    mode, op = setting["mode"], payload["operation"]
    if mode in ("sql", "manual"):
        return dml.apply(op, local)
    if mode == "procedure":
        result = procedure(dml, setting["target"], payload)
    elif mode == "plugin":
        result = plugin(dml, setting["target"], payload)
    else:
        require(mode == "rest" and setting["status"] == "dispatch", "business-route")
        if dml.source and not dml.source.internal:
            dml.source.conn.rollback()
        result = send(db, setting, payload)
        if dml.source and not dml.source.internal:
            dml.source.begin(True)
    if op == "create":
        require(type(result) in (str, int) and 0 < len(str(result)) <= 160, "business-local-id")
        return json.dumps([str(result)])
    if op == "delete":
        keys = dml.identity | dict(zip(dml.s.identity, json.loads(local)))
        if dml.lookup(dml.s.root, keys):
            raise Fault(409, "business-delete")
    return local
