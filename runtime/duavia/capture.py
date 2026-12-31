from contextlib import closing
from time import monotonic, time

import pymysql
from pymysqlreplication import BinLogStreamReader
from pymysqlreplication.event import HeartbeatLogEvent, QueryEvent, RotateEvent, XidEvent
from pymysqlreplication.row_event import WriteRowsEvent

from . import binlog
from .db import Fault
from .events import publish
from .publication import Publication


class Capture:
    def __init__(self, db):
        self.db = db

    def status_sql(self):
        return "SHOW BINARY LOG STATUS" if self.db.config.get("mysqlVersion", 80400) >= 80200 else "SHOW MASTER STATUS"

    def connection(self):
        cfg = self.db.config
        return dict(host=cfg["host"], port=int(cfg["port"]), ssl=self.db.tls(), charset="utf8mb4",
                    user=cfg["cdc"]["user"], password=cfg["cdc"]["password"], connect_timeout=5, read_timeout=20)

    def initialize(self):
        with self.db.sql().cursor() as cur:
            cur.execute("SELECT slot FROM ixl_cdc_offsets WHERE slot=1")
            if cur.fetchone():
                return
            if self.db.config.get("legacyMysql"):
                from .mysql_install import source_uuid
                cur.execute("""INSERT INTO ixl_cdc_offsets(slot,source_uuid,binlog_file,binlog_pos)
                             VALUES(1,%s,'outbox',4)""", (source_uuid(self.db.config),))
                return
            cur.execute("SELECT event_id FROM ixl_outbox LIMIT 1")
            if cur.fetchone():
                raise Fault(409, "unreconciled-outbox")
            with pymysql.connect(**self.connection()) as conn, conn.cursor() as source:
                source.execute("SELECT @@server_uuid")
                uuid = source.fetchone()[0]
                source.execute(self.status_sql())
                point = source.fetchone()
                if not point:
                    raise Fault(409, "binlog-disabled")
            cur.execute("INSERT INTO ixl_cdc_offsets(slot,source_uuid,binlog_file,binlog_pos) VALUES(1,%s,%s,%s)",
                        (uuid, point[0], point[1]))

    def point(self, repair=False):
        with self.db.sql().cursor() as cur:
            cur.execute("SELECT * FROM ixl_cdc_offsets WHERE slot=1")
            point = cur.fetchone()
            if not point or (point["blocked"] and not repair):
                raise Fault(409, "reconciliation-required")
            if self.db.config.get("legacyMysql"):
                from .mysql_install import source_uuid
                if point["source_uuid"] != source_uuid(self.db.config) or point["binlog_file"] != "outbox":
                    raise Fault(409, "source-changed")
                return "outbox", 4
        with pymysql.connect(**self.connection()) as conn, conn.cursor() as source:
            source.execute("SELECT @@server_uuid")
            if source.fetchone()[0] != point["source_uuid"]:
                raise Fault(409, "source-changed")
            source.execute("SHOW BINARY LOGS")
            available = {row[0]: row[1] for row in source.fetchall()}
            if available.get(point["binlog_file"], 0) < point["binlog_pos"]:
                raise Fault(409, "binlog-missing")
        return point["binlog_file"], point["binlog_pos"]

    def reconcile(self):
        status = self.db.status()
        if not status.get("exclusive") or not status.get("paused"):
            raise Fault(409, "pause-required")
        self.point(repair=True)
        with self.db.sql().cursor() as cur:
            cur.execute("UPDATE ixl_cdc_offsets SET blocked=FALSE WHERE slot=1")
        self.db.reconcile()

    def commit(self, pending, file, pos, ddl):
        publication = Publication(self.db)
        for index, event in enumerate(pending):
            if not self.db.running():
                return False
            with self.db.tx():
                scope = publication.plan(event, {"file": file, "pos": pos, "row": index})
            if scope:
                publish(scope)
        self.checkpoint(file, pos, ddl)
        return True

    def checkpoint(self, file, pos, ddl):
        with self.db.tx(), self.db.sql().cursor() as cur:
            if ddl:
                cur.execute("INSERT INTO ixl_cdc_history(binlog_file,binlog_pos,ddl) VALUES(%s,%s,%s)", (file, pos, ddl))
            cur.execute("UPDATE ixl_cdc_offsets SET binlog_file=%s,binlog_pos=%s WHERE slot=1 AND blocked=FALSE", (file, pos))

    def python_events(self, stream):
        for event in stream:
            if not self.db.running():
                return
            if isinstance(event, WriteRowsEvent):
                if event.table == "ixl_outbox" and event.schema == self.db.config["database"]:
                    for row in event.rows:
                        identifier = next(iter(row["values"].values()))
                        yield {"type": "row", "id": identifier.decode() if isinstance(identifier, bytes) else identifier}
                continue
            if isinstance(event, (HeartbeatLogEvent, RotateEvent)):
                continue
            ddl = None
            if isinstance(event, QueryEvent):
                statement = event.query.strip()
                action = statement.split(" ", 1)[0].upper()
                if action == "ROLLBACK":
                    yield {"type": "rollback"}
                    continue
                if action in {"ALTER", "CREATE", "DROP", "RENAME"} and "ixl_outbox" in statement.lower():
                    ddl = statement
                elif action != "COMMIT":
                    continue
            yield dict(type="commit", file=stream.log_file, pos=stream.log_pos, ddl=ddl, timestamp=event.timestamp)

    def consume(self, events):
        pending = []
        last = monotonic()
        self.db.update_status(cdc="running", cdc_lag_ms=0)
        for event in events:
            if not self.db.running():
                return
            kind = event["type"]
            if kind == "row":
                pending.append(event["id"])
                continue
            if kind == "rollback":
                pending.clear()
                continue
            if kind != "commit":
                raise ValueError("connector-event")
            if not pending and not event["ddl"] and monotonic() - last < 30:
                continue
            if not self.commit(pending, event["file"], event["pos"], event["ddl"]):
                return
            last = monotonic()
            pending.clear()
            self.db.update_status(cdc="running", cdc_lag_ms=max(0, int((time() - event["timestamp"]) * 1000)))

    def read(self, file, pos):
        name = binlog.connector()
        if name != "python":
            from .native_publication import capture
            capture(self, name, file, pos)
            return
        stream = BinLogStreamReader(connection_settings=self.connection(), server_id=int(self.db.config["serverId"]),
            resume_stream=True, log_file=file, log_pos=pos, only_tables=["ixl_outbox"],
            only_schemas=[self.db.config["database"]], only_events=[WriteRowsEvent, XidEvent, QueryEvent, HeartbeatLogEvent, RotateEvent],
            blocking=True, slave_heartbeat=2, verify_checksum=True, enable_logging=False, use_column_name_cache=False)
        with closing(stream):
            self.consume(self.python_events(stream))

    def run(self):
        if not self.db.running():
            return
        try:
            file, pos = self.point()
            if self.db.config.get("legacyMysql"):
                from .mysql_outbox import plan
                return plan(self.db)
            self.read(file, pos)
            if self.db.running():
                raise Fault(503, "cdc-stopped")
            self.db.update_status(cdc="stopped")
        except Exception:
            self.db.update_status(cdc="reconciliation_required")
            self.db.save("reconcile", "1")
            with self.db.sql().cursor() as cur:
                cur.execute("UPDATE ixl_cdc_offsets SET blocked=TRUE WHERE slot=1")
            raise Fault(503, "reconciliation-required") from None
