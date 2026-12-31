import json
import random
from uuid import uuid4

from .db import Fault
from .binlog import connector
from .rest_delivery import public_event


def limits(db):
    with db.sql().cursor() as cur:
        cur.execute("SELECT setting_key,setting_value FROM ixl_settings")
        settings = {row["setting_key"]: max(1, row["setting_value"]) for row in cur.fetchall()}
    settings["lease_seconds"] = max(settings.get("lease_seconds", 90), settings.get("timeout_seconds", 30) + 60)
    return settings


def can_export(db, scope, connection):
    settings = limits(db)
    with db.sql().cursor() as cur:
        cur.execute("""SELECT c.backpressure,COUNT(d.delivery_id) AS backlog FROM ixl_connections c
            LEFT JOIN ixl_deliveries d ON d.scope_id=c.scope_id AND d.destination_id=c.connection_id
            AND d.status NOT IN ('accepted','published','abandoned')
            WHERE c.scope_id=%s AND c.connection_id=%s GROUP BY c.backpressure""", (scope, connection))
        row = cur.fetchone()
        high = settings.get("backlog_high", 10000)
        low = min(high, settings.get("backlog_low", 5000))
        paused = row["backlog"] >= (low if row["backpressure"] else high)
        if paused != row["backpressure"]:
            cur.execute("UPDATE ixl_connections SET backpressure=%s WHERE scope_id=%s AND connection_id=%s",
                        (paused, scope, connection))
        return not paused


def lease(db, route, settings, message=None):
    args = (route["scope_id"], route["connection_id"])
    condition = """((d.status IN ('pending','retry','queued') AND d.next_attempt_at<=UTC_TIMESTAMP(6))
                   OR (d.status='processing' AND d.lease_until<UTC_TIMESTAMP(6)))"""
    if message is not None:
        condition = "d.status='queued' AND d.delivery_id=%s"
        args += (message["delivery_id"],)
    with db.tx(), db.sql().cursor() as cur:
        cur.execute(f"""SELECT d.* FROM ixl_deliveries d JOIN ixl_objects o ON o.object_key=d.object_key
            LEFT JOIN ixl_deliveries p ON p.scope_id=d.scope_id AND p.destination_id=d.destination_id
                AND p.object_key=d.object_key AND p.local_key=d.local_key AND p.cdc_order<d.cdc_order
                AND p.status NOT IN ('accepted','published','abandoned')
            WHERE o.status='active' AND d.scope_id=%s AND d.destination_id=%s AND {condition} AND p.delivery_id IS NULL
            ORDER BY d.cdc_order LIMIT 1 FOR UPDATE OF d SKIP LOCKED""", args)
        row = cur.fetchone()
        if not row:
            return None
        body = json.loads(row["body"])
        if message is not None and message != public_event(body):
            raise Fault(409, "divergent-delivery")
        row["correlation"] = body["correlation_id"]
        if row["status"] == "processing":
            cur.execute("""UPDATE ixl_delivery_attempts SET finished_at=UTC_TIMESTAMP(6),status='expired',error_code='lease-expired'
                WHERE delivery_id=%s AND attempt_no=%s""", (row["delivery_id"], row["attempt_no"]))
        row["attempt_no"] += 1
        row["lease_id"] = str(uuid4())
        cur.execute("""UPDATE ixl_deliveries SET lease_id=%s,lease_until=TIMESTAMPADD(SECOND,%s,UTC_TIMESTAMP(6)),
            attempt_no=%s,status='processing',error_code=NULL WHERE delivery_id=%s""",
            (row["lease_id"], settings["lease_seconds"], row["attempt_no"], row["delivery_id"]))
        cur.execute("""INSERT INTO ixl_delivery_attempts(delivery_id,attempt_no,started_at,status)
            VALUES(%s,%s,UTC_TIMESTAMP(6),'processing')""", (row["delivery_id"], row["attempt_no"]))
        return row


def finish(db, row, settings, outcome):
    state, status, code, after = outcome
    delay = settings["lease_seconds"]
    with db.tx(), db.sql().cursor() as cur:
        failures = 0
        if state == "retry":
            cur.execute("""SELECT COUNT(*) AS failures FROM ixl_delivery_attempts WHERE delivery_id=%s
                AND status IN ('expired','retry')""", (row["delivery_id"],))
            failures = cur.fetchone()["failures"]
        limit = failures + 2 if code == "network-offline" else settings.get("max_attempts", 8)
        if connector() != "python":
            from .native_worker import exchange
            result = exchange(dict(action="finish", state=state, failures=failures, after=after,
                                   max_attempts=limit, lease_seconds=delay,
                                   retry_seconds=settings.get("retry_seconds", 5),
                                   retry_cap_seconds=settings.get("retry_cap_seconds", 900)))
            state, delay = result["state"], result["delay"]
        elif state == "retry":
            if failures + 1 >= limit:
                state = "failed"
            initial, cap = settings.get("retry_seconds", 5), settings.get("retry_cap_seconds", 900)
            delay = max(after, min(cap, round(initial * 2 ** min(failures, 30) * random.uniform(0.8, 1.2))))
        cur.execute("""UPDATE ixl_deliveries SET status=%s,error_code=%s,lease_id=NULL,lease_until=NULL,
            next_attempt_at=TIMESTAMPADD(SECOND,%s,UTC_TIMESTAMP(6))
            WHERE delivery_id=%s AND scope_id=%s AND destination_id=%s AND status='processing'
             AND lease_id=%s AND lease_until>UTC_TIMESTAMP(6)""",
            (state, code, delay, row["delivery_id"], row["scope_id"], row["destination_id"], row["lease_id"]))
        if cur.rowcount != 1:
            return False
        cur.execute("""UPDATE ixl_delivery_attempts SET finished_at=UTC_TIMESTAMP(6),status=%s,http_status=%s,error_code=%s
             WHERE delivery_id=%s AND attempt_no=%s""", (state, status, code, row["delivery_id"], row["attempt_no"]))
        return True
