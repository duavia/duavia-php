import json


def beyond(file, pos, point):
    if file == "outbox" and point["file"] == "outbox":
        return True
    if file == point["file"]:
        return pos > point["pos"]
    current, _, current_part = file.rpartition(".")
    prior, _, prior_part = point["file"].rpartition(".")
    return (current == prior and current_part.isdecimal() and prior_part.isdecimal()
            and int(current_part) > int(prior_part))


def remove(cur, identifier):
    cur.execute("DELETE FROM ixl_delivery_attempts WHERE delivery_id=%s", (identifier,))
    cur.execute("DELETE FROM ixl_deliveries WHERE delivery_id=%s", (identifier,))


def captures(cur, days):
    cur.execute("SELECT binlog_file,binlog_pos FROM ixl_cdc_offsets WHERE slot=1 AND blocked=FALSE")
    durable = cur.fetchone()
    if not durable:
        return
    cur.execute("""SELECT o.event_id,o.cdc_position FROM ixl_outbox o
        LEFT JOIN ixl_deliveries d ON d.event_id=o.event_id
            AND (d.status NOT IN ('accepted','published','abandoned') OR d.updated_at>=DATE_SUB(UTC_TIMESTAMP(6),INTERVAL %s DAY))
        WHERE d.delivery_id IS NULL AND o.planned_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL %s DAY)
        ORDER BY o.planned_at LIMIT 100 FOR UPDATE SKIP LOCKED""", (days, days))
    for row in cur.fetchall():
        if not row["cdc_position"] or not beyond(durable["binlog_file"], durable["binlog_pos"], json.loads(row["cdc_position"])):
            continue
        cur.execute("""SELECT delivery_id,status,updated_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL %s DAY) AS expired
            FROM ixl_deliveries WHERE event_id=%s FOR UPDATE""", (days, row["event_id"]))
        deliveries = cur.fetchall()
        if any(d["status"] not in ("accepted", "published", "abandoned") or not d["expired"] for d in deliveries):
            continue
        for delivery in deliveries:
            remove(cur, delivery["delivery_id"])
        cur.execute("DELETE FROM ixl_outbox WHERE event_id=%s", (row["event_id"],))


def purge(cur, replay, dedup):
    batches = (
        ("export_items", "batch_id,object_key,local_key", "created_at", replay,
         "JOIN ixl_exports x ON x.batch_id=t.batch_id LEFT JOIN ixl_outbox o ON o.batch_id=t.batch_id",
         "x.status='completed' AND o.event_id IS NULL"),
        ("exports", "batch_id", "created_at", dedup,
         "LEFT JOIN ixl_export_items i ON i.batch_id=t.batch_id LEFT JOIN ixl_outbox o ON o.batch_id=t.batch_id",
         "t.status='completed' AND i.batch_id IS NULL AND o.event_id IS NULL"),
        ("inbox", "request_id", "updated_at", dedup,
         "LEFT JOIN ixl_deliveries d ON d.request_id=t.request_id LEFT JOIN ixl_exports x ON x.request_id=t.request_id",
         "t.status IN ('applied','conflict','rejected') AND d.delivery_id IS NULL AND x.batch_id IS NULL"),
        ("causality", "scope_id,root_event_id,object_key,logical_identity", "applied_at", dedup,
         "LEFT JOIN ixl_outbox o ON o.scope_id=t.scope_id AND o.root_event_id=t.root_event_id "
         "LEFT JOIN ixl_inbox i ON i.request_id=t.request_id", "o.event_id IS NULL AND i.request_id IS NULL"))
    for table, columns, time, days, joins, condition in batches:
        keys = columns.split(",")
        query = f"SELECT t.{',t.'.join(keys)} FROM ixl_{table} t {joins} WHERE {condition}"
        cur.execute(query + f" AND t.{time}<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL %s DAY) LIMIT 500 FOR UPDATE", (days,))
        predicate = " AND ".join(key + "=%s" for key in keys)
        for item in cur.fetchall():
            cur.execute(f"DELETE FROM ixl_{table} WHERE {predicate}", tuple(item[k] for k in keys))


def expire(db, settings):
    replay = settings.get("replay_days", 30)
    dedup = max(replay, 90, settings.get("dedup_days", 90))
    with db.sql().cursor() as cur:
        cur.execute("DELETE FROM ixl_webhook_nonces WHERE expires_at<UTC_TIMESTAMP(6) LIMIT 500")
        cur.execute("DELETE FROM ixl_ip_limits WHERE minute_id < UNIX_TIMESTAMP() DIV 60 - 1 LIMIT 5000")
        cur.execute("DELETE FROM ixl_sessions WHERE expires_at<UTC_TIMESTAMP(6) LIMIT 500")
        cur.execute("DELETE FROM ixl_audit WHERE created_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL %s DAY) LIMIT 500",
                    (settings.get("audit_days", 365),))
        if not db.running() or db.status().get("cdc") != "running":
            return
        with db.tx():
            captures(cur, replay)
        with db.tx():
            cur.execute("""SELECT delivery_id FROM ixl_deliveries WHERE request_id IS NOT NULL AND status IN ('accepted','abandoned')
                AND updated_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL %s DAY)
                LIMIT 200 FOR UPDATE SKIP LOCKED""", (replay,))
            for row in cur.fetchall():
                remove(cur, row["delivery_id"])
        if db.config.get("mysqlVersion", 80400) < 40100:
            with db.tx():
                purge(cur, replay, dedup)
            return
        cur.execute("""DELETE FROM ixl_export_items WHERE created_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL %s DAY)
            AND EXISTS (SELECT 1 FROM ixl_exports x WHERE x.batch_id=ixl_export_items.batch_id
                AND x.status='completed')
            AND NOT EXISTS (SELECT 1 FROM ixl_outbox o WHERE o.batch_id=ixl_export_items.batch_id)
            LIMIT 500""", (replay,))
        cur.execute("""DELETE FROM ixl_exports WHERE created_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL %s DAY)
            AND status='completed'
            AND NOT EXISTS (SELECT 1 FROM ixl_export_items i WHERE i.batch_id=ixl_exports.batch_id)
            AND NOT EXISTS (SELECT 1 FROM ixl_outbox o WHERE o.batch_id=ixl_exports.batch_id)
            LIMIT 500""", (dedup,))
        cur.execute("""DELETE FROM ixl_inbox WHERE updated_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL %s DAY)
            AND status IN ('applied','conflict','rejected')
            AND NOT EXISTS (SELECT 1 FROM ixl_deliveries d WHERE d.request_id=ixl_inbox.request_id)
            AND NOT EXISTS (SELECT 1 FROM ixl_exports x WHERE x.request_id=ixl_inbox.request_id)
            LIMIT 500""", (dedup,))
        cur.execute("""DELETE FROM ixl_causality WHERE applied_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL %s DAY)
            AND NOT EXISTS (SELECT 1 FROM ixl_outbox o WHERE o.scope_id=ixl_causality.scope_id
                AND o.root_event_id=ixl_causality.root_event_id)
            AND NOT EXISTS (SELECT 1 FROM ixl_inbox i WHERE i.request_id=ixl_causality.request_id)
            LIMIT 500""", (dedup,))
