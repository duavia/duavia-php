from contextlib import contextmanager, closing
import ctypes
import os
import select
import struct
import pymysql
from .db import Fault
from .mysql_catalog import rows
from .mysql_session import connect
from .mysql_watch_log import NAME, changes, open_log
from .source_db import source_connection
from .worker_signals import SOURCE

DIRECTORY = "DUAVIA_MYSQL_BINLOG_DIR"
EVENT = struct.Struct("iIII")
MODIFY, CLOSE_WRITE, MOVED_FROM, MOVED_TO, CREATE, DELETE = 2, 8, 64, 128, 256, 512
SELF, OVERFLOW, LOST = 1024 | 2048, 16384, 8192 | 32768


def required(db):
    cfg = db.config.get("source", {})
    return cfg.get("driver") == "mysql-odbc" or (cfg.get("driver") == "mysql" and bool(
        cfg.get("internal") or cfg.get("binlogFile") or cfg.get("mysqlVersion", 80000) < 80000 or os.getenv(DIRECTORY)))


@contextmanager
def watch():
    path = os.getenv(DIRECTORY, "")
    if not os.path.isabs(path):
        raise Fault(422, "mysql-binlog-dir")
    directory = channel = -1
    try:
        try:
            directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
            libc = ctypes.CDLL(None, use_errno=True)
            channel = libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
            mask = MODIFY | CLOSE_WRITE | MOVED_FROM | MOVED_TO | CREATE | DELETE | SELF
            if channel < 0 or libc.inotify_add_watch(channel, os.fsencode(f"/proc/self/fd/{directory}"), mask) < 0:
                raise Fault(422, "mysql-binlog-dir")
        except (AttributeError, OSError) as exc:
            raise Fault(422, "mysql-binlog-dir") from exc
        yield directory, channel
    finally:
        if channel >= 0:
            os.close(channel)
        if directory >= 0:
            os.close(directory)


def status(db, source=None):
    cfg = db.config["source"]
    sql = "SHOW BINARY LOG STATUS" if cfg["mysqlVersion"] >= 80200 else "SHOW MASTER STATUS"
    try:
        if cfg.get("internal"):
            with closing(connect(db, db.config["cdc"], select_schema=False)) as conn:
                result = rows(conn, sql)
        elif source is None:
            with source_connection(db) as reader:
                return status(db, reader)
        else:
            if source.legacy:
                from .mysql_session import database_errors
                with database_errors(True):
                    result = source.query(sql)
            else:
                result = source.query(sql)
        if not result:
            raise Fault(422, "binlog-disabled")
        row = {k.lower(): v for k, v in result[0].items()}
        name = row["file"]
        return name.decode() if isinstance(name, bytes) else str(name), int(row["position"])
    except (pymysql.MySQLError, KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, pymysql.MySQLError) and exc.args and exc.args[0] == 1045:
            raise Fault(422, "invalid-credentials" if cfg.get("internal") else "source-credentials") from exc
        raise Fault(422, "binlog-disabled") from exc


def prepare(db, source):
    cfg = db.config["source"]
    if cfg["driver"] not in ("mysql", "mysql-odbc"):
        return
    cfg["mysqlVersion"] = source.mysql_version
    cfg["database"] = source.mysql_database
    if required(db):
        with watch() as (directory, _):
            name, position = status(db, source)
            os.close(open_log(directory, name, position))
            cfg["binlogFile"] = name


def changed(channel, name):
    payload = os.read(channel, 65536)
    offset = 0
    modified = rotate = False
    while offset < len(payload):
        _, mask, _, size = EVENT.unpack_from(payload, offset)
        offset += EVENT.size
        target = os.fsdecode(payload[offset:offset + size].partition(b"\0")[0])
        offset += size
        if mask & (SELF | LOST):
            raise Fault(503, "mysql-binlog-dir")
        if mask & OVERFLOW:
            rotate = True
        if target == name:
            modified = True
            if mask & (DELETE | MOVED_FROM | MOVED_TO | CREATE):
                rotate = True
        elif NAME.fullmatch(target) and target.rsplit(".", 1)[0] == name.rsplit(".", 1)[0]:
            rotate = True
    return modified, rotate


def refresh(db, tables):
    from .source_sync import synchronize
    try:
        return synchronize(db, monitored=True, tables=tables) or set()
    finally:
        db.close()


def monitor(db, stop):
    cfg = db.config["source"]
    with watch() as (directory, events), SOURCE.channel() as control:
        while db.running() and not stop.is_set():
            name, position = status(db)
            if cfg.get("binlogFile", name).rsplit(".", 1)[0] != name.rsplit(".", 1)[0]:
                raise Fault(503, "mysql-binlog-file")
            fd = open_log(directory, name, position)
            try:
                delayed = refresh(db, None)
                while db.running() and not stop.is_set():
                    ready, _, _ = select.select([events, control], [], [])
                    tables = set()
                    if control in ready:
                        os.read(control, 65536)
                        hints = SOURCE.wait(stop, 0)
                        if None in hints:
                            SOURCE.send()
                            return
                        if "refresh" in hints:
                            tables = None
                        elif hints:
                            tables.update(delayed)
                    if events in ready:
                        active, rotate = changed(events, name)
                        if rotate:
                            break
                        if active:
                            position, current = changes(fd, position, cfg["mysqlVersion"], cfg["database"])
                            tables = None if current is None or tables is None else tables | current
                    if tables is None or tables:
                        delayed = refresh(db, None if tables is None else delayed | tables)
            finally:
                os.close(fd)
