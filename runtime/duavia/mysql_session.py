from contextlib import contextmanager, closing
import re
import pymysql
from .db import Fault
from .mysql_compat import adapt, placeholders

_BINARY = {"local_key", "first_ip", "last_ip", "address", "verifier", "invite", "public_key", "recovery"}

def as_text(value):
    return value.decode("utf8") if isinstance(value, bytes) else value


@contextmanager
def database_errors(odbc):
    if not odbc:
        yield
        return
    import pyodbc
    try:
        yield
    except pyodbc.Error as exc:
        state = str(exc.args[0]) if exc.args else ""
        if state in ("IM002", "IM003"):
            raise Fault(503, "mysql-dsn") from exc
        if state.startswith("23") or isinstance(exc, pyodbc.IntegrityError):
            code = 1062 if "1062" in str(exc) else 0
            raise pymysql.IntegrityError(code, "mysql-constraint") from exc
        raise pymysql.OperationalError(1045 if state.startswith("28") else 0, "mysql-odbc") from exc


class Cursor:
    def __init__(self, conn):
        self.connection = conn
        with database_errors(conn.odbc):
            self.raw = conn.raw.cursor()
        self.rowcount = 0

    @property
    def lastrowid(self):
        return getattr(self.raw, "lastrowid", None)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self.raw.close()

    def nextset(self):
        return self.raw.nextset()

    def _execute(self, sql, args):
        if self.connection.odbc and args:
            sql, args = placeholders(sql, args)
        with database_errors(self.connection.odbc):
            if args:
                self.raw.execute(sql, args)
            else:
                self.raw.execute(sql)
            self.rowcount = self.raw.rowcount
            self.keys = [d[0] for d in self.raw.description or ()]

    def execute(self, sql, args=None):
        statement, values, conflict = adapt(sql, args or (), self.connection.mysql_version)
        try:
            self._execute(statement, values)
        except pymysql.IntegrityError as exc:
            if conflict is False or exc.args[0] != 1062:
                raise
            if conflict:
                self._execute(*conflict)
            else:
                self.rowcount = 0
        return self.rowcount

    def executemany(self, sql, batch):
        self.rowcount = sum(self.execute(sql, args) for args in batch)
        return self.rowcount

    def row(self, values):
        if values is None:
            return None
        result = dict(zip(self.keys, values))
        for key, value in result.items():
            if key not in _BINARY:
                result[key] = as_text(value)
            elif isinstance(value, bytearray):
                result[key] = bytes(value)
        return result

    def fetchone(self):
        with database_errors(self.connection.odbc):
            return self.row(self.raw.fetchone())

    def fetchall(self):
        with database_errors(self.connection.odbc):
            return [self.row(row) for row in self.raw.fetchall()]

    def __iter__(self):
        while (item := self.fetchone()) is not None:
            yield item


class Session:
    def __init__(self, raw, version, odbc):
        self.raw, self.mysql_version, self.odbc = raw, version, odbc
        self.open = True

    def cursor(self):
        return Cursor(self)

    def begin(self):
        with database_errors(self.odbc):
            if self.odbc:
                self.raw.autocommit = False
            else:
                self.raw.begin()

    def commit(self):
        with database_errors(self.odbc):
            if self.odbc and self.raw.autocommit:
                return
            self.raw.commit()
            if self.odbc:
                self.raw.autocommit = True

    def rollback(self):
        with database_errors(self.odbc):
            if self.odbc and self.raw.autocommit:
                return
            self.raw.rollback()
            if self.odbc:
                self.raw.autocommit = True

    def close(self):
        self.open = False
        self.raw.close()


def odbc_login(cfg, login, select_schema=True):
    try:
        import pyodbc
    except ImportError as exc:
        raise Fault(503, "mysql-driver-missing") from exc
    entries = {"DSN": cfg["mysqlDsn"], "DATABASE": cfg["database"], "UID": login["user"], "PWD": login["password"]}
    if not select_schema:
        del entries["DATABASE"]
    value = ";".join(k + "={" + v.replace("}", "}}") + "}" for k, v in entries.items())
    with database_errors(True):
        return pyodbc.connect(value, ansi=True, autocommit=True, timeout=8)


def connect(db, login, install=False, select_schema=True):
    cfg = db.config
    version, odbc = cfg.get("mysqlVersion", 80400), bool(cfg.get("mysqlDsn"))
    charset = "utf8" if version < 50503 or install else "utf8mb4"
    raw = odbc_login(cfg, login, select_schema) if odbc else pymysql.connect(
        host=cfg["host"], port=cfg["port"], database=cfg["database"] if select_schema else None, **login, charset=charset,
        ssl=db.tls(), autocommit=True, connect_timeout=6)
    try:
        with closing(raw.cursor()) as cur, database_errors(odbc):
            if install:
                cur.execute("SELECT VERSION(), DATABASE()")
                release, database = map(as_text, cur.fetchone())
                match = re.match(r"^(4|5|8|9)\.(\d+)\.(\d+)", release)
                if not match or "mariadb" in release.lower() or database != cfg["database"]:
                    raise Fault(422, "mysql-version")
                major, minor, patch = map(int, match.groups())
                if minor > 99 or patch > 99:
                    raise Fault(422, "mysql-version")
                version = major * 10000 + minor * 100 + patch
                if (version < 40103 and not odbc) or (version >= 80000 and odbc):
                    raise Fault(422, "mysql-dsn")
                if db.ready() and bool(cfg.get("legacyMysql")) != (version < 80000):
                    raise Fault(409, "source-changed")
                cfg.update(mysqlVersion=version, legacyMysql=version < 80000)
                if version >= 50503 and not odbc:
                    raw.set_character_set("utf8mb4")
                if cfg["legacyMysql"] and (not cfg.get("source") or cfg["source"].get("internal")):
                    cfg["source"] = dict(driver="mysql-odbc" if odbc else "mysql", internal=True, writes=True,
                                         ca=cfg.get("mysqlCa"), mysqlVersion=version, legacyMysql=True,
                                         host=cfg["host"], port=cfg["port"], database=database, **cfg["runtime"])
                    if odbc:
                        cfg["source"]["dsn"] = cfg["mysqlDsn"]
            if version >= 40103:
                cur.execute("SET SESSION time_zone='+00:00'")
            if odbc and version >= 40100:
                cur.execute("SET NAMES utf8mb4" if version >= 50503 else "SET NAMES utf8")
            cur.execute("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        if version >= 80019 and not odbc:
            raw.cursorclass = pymysql.cursors.DictCursor
            raw.mysql_version = version
            return raw
        return Session(raw, version, odbc)
    except BaseException:
        raw.close()
        raise
