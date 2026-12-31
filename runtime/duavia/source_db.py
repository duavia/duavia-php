from contextlib import contextmanager, closing
from datetime import date
from decimal import Decimal
from pathlib import Path
import re
import sqlite3
import ssl
import tempfile

import pymysql
from .db import Fault
from .shape import name, require
from .source_sqlserver import sqlserver_credentials, sqlserver_login


def source_config(data):
    require(type(data) is dict, "source-config")
    driver = data.get("driver")
    require(driver in ("mysql", "mysql-odbc", "mariadb", "postgresql", "sqlite", "oracle", "sqlserver"), "source-driver")
    cfg = {"driver": driver, "writes": data.get("writes") is True}
    if driver == "sqlite":
        path = Path(data["database"])
        require(path.is_absolute() and path.is_file(), "source-file")
        return dict(cfg, database=str(path.resolve()))
    if driver in ("mysql-odbc", "sqlserver"):
        require(type(data.get("dsn")) is str and re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", data["dsn"]), "source-dsn")
        credentials = sqlserver_credentials(data) if driver == "sqlserver" else {}
        return dict(cfg, dsn=data["dsn"], **credentials)
    for k in ("host", "database", "user", "password"):
        require(isinstance(data.get(k), str) and data[k] and "\0" not in data[k], "source-config")
        cfg[k] = data[k]
    require(re.fullmatch(r"[a-zA-Z0-9._:-]{1,253}", cfg["host"])
            and re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", cfg["database"]), "source-host")
    require(type(data["port"]) is int and 0 < data["port"] < 65536, "source-port")
    ca = data.get("ca") or ""
    require(type(ca) is str and (not ca or "BEGIN CERTIFICATE" in ca), "source-ca")
    return dict(cfg, port=data["port"], ca=ca)


def connect(config):
    cfg = {k: v for k, v in config.items() if k not in ("binlogFile", "mysqlVersion")}
    driver = cfg.pop("driver")
    cfg.pop("writes")
    if driver == "sqlite":
        conn = sqlite3.connect(Path(cfg["database"]).as_uri() + "?mode=rw", uri=True, isolation_level=None)
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        return conn
    if driver in ("mysql-odbc", "sqlserver"):
        import pyodbc
        dsn = "DSN=" + cfg["dsn"] + (sqlserver_login(cfg) if driver == "sqlserver" else "")
        return pyodbc.connect(dsn, timeout=8, autocommit=False, ansi=driver == "mysql-odbc")
    ca = cfg.pop("ca")
    if driver == "postgresql":
        import psycopg
        cfg["dbname"] = cfg.pop("database")
        with tempfile.NamedTemporaryFile(mode="w") as pem:
            if ca:
                pem.write(ca)
                pem.flush()
            return psycopg.connect(**cfg, sslmode="verify-full", sslrootcert=pem.name if ca else "system",
                                   connect_timeout=8, options="-c timezone=UTC -c statement_timeout=60000")
    tls = ssl.create_default_context(cadata=ca or None)
    if driver == "oracle":
        import oracledb
        oracledb.defaults.fetch_decimals = True
        cfg["service_name"] = cfg.pop("database")
        conn = oracledb.connect(**cfg, protocol="tcps", ssl_context=tls, ssl_server_dn_match=True, tcp_connect_timeout=8)
        conn.call_timeout = 60000
        return conn
    charset = "utf8" if driver == "mysql" and config.get("mysqlVersion", 0) < 50503 else "utf8mb4"
    conn = pymysql.connect(**cfg, charset=charset, ssl=tls, connect_timeout=8, read_timeout=60,
                           write_timeout=60, init_command="SET SESSION time_zone='+00:00'")
    if not conn._secure:
        conn.close()
        raise Fault(503, "source-tls")
    return conn


class Source:
    def __init__(self, cfg, conn):
        self.conn, self.internal = conn, cfg.get("internal", False)
        self.legacy = cfg["driver"] == "mysql-odbc"
        self.dialect = "mysql" if self.legacy else cfg["driver"]
        self.mysql = self.dialect in ("mysql", "mariadb")
        self.pg = self.dialect == "postgresql"
        self.oracle = self.dialect == "oracle"
        self.mssql = self.dialect == "sqlserver"
        self.sqlite = self.dialect == "sqlite"

    def quote(self, key):
        if self.mssql:
            return "[" + name(key) + "]"
        char = chr(96) if self.mysql else '"'
        return char + name(key) + char

    def execute(self, cur, sql, args):
        if self.legacy or self.sqlite or self.mssql:
            sql = sql.replace("%s", "?")
        if self.oracle:
            indexes = iter(range(1, len(args) + 1))
            sql = re.sub("%s", lambda _: ":" + str(next(indexes)), sql)
        if self.sqlite:
            args = tuple(str(v) if isinstance(v, (Decimal, date)) else v for v in args)
        cur.execute(sql, args) if args else cur.execute(sql)

    def stream(self, sql, *args):
        cursor = self.conn.cursor(pymysql.cursors.SSCursor) if self.mysql and not self.legacy else (
            self.conn.cursor(name="duavia_read") if self.pg and sql.startswith("SELECT ") else self.conn.cursor())
        with closing(cursor) as cur:
            self.execute(cur, sql, args)
            keys = [desc[0].lower() for desc in cur.description]
            for row in cur:
                yield dict(zip(keys, (v.read() if self.oracle and hasattr(v, "read") else v for v in row)))

    def query(self, sql, *args):
        return list(self.stream(sql, *args))

    def change(self, sql, *args):
        with closing(self.conn.cursor()) as cur:
            self.execute(cur, sql, args)
            return cur.rowcount

    def insert(self, table, values, key):
        cols = ",".join(self.quote(k) for k in values)
        params = tuple(values.values())
        sql = "INSERT INTO " + self.quote(table)
        if values or self.mysql:
            sql += f" ({cols}) VALUES (" + ",".join(["%s"] * len(values)) + ")"
        elif self.oracle:
            sql += " (" + self.quote(key) + ") VALUES (DEFAULT)"
        else:
            sql += " DEFAULT VALUES"
        with closing(self.conn.cursor()) as cur:
            if key and self.pg:
                sql += " RETURNING " + self.quote(key)
            if key and self.oracle:
                result = cur.var(int)
                sql += " RETURNING " + self.quote(key) + " INTO %s"
                params += (result,)
            if key and self.mssql:
                sql = "SET NOCOUNT ON; " + sql + "; SELECT CONVERT(bigint,SCOPE_IDENTITY())"
            self.execute(cur, sql, params)
            if not key:
                return
            if self.oracle:
                return result.getvalue()[0]
            if self.legacy:
                cur.execute("SELECT LAST_INSERT_ID()")
            if self.mssql or self.pg or self.legacy:
                return cur.fetchone()[0]
            return cur.lastrowid

    def begin(self, write=False):
        if self.sqlite:
            self.change("BEGIN IMMEDIATE" if write else "BEGIN")
        elif self.oracle:
            self.change("ALTER SESSION SET TIME_ZONE = '+00:00'")
            self.change("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
        else:
            self.change("SET TRANSACTION ISOLATION LEVEL " + ("SERIALIZABLE" if self.mssql else "REPEATABLE READ"))
            if self.mysql and not self.legacy:
                self.conn.begin()


@contextmanager
def source_connection(db, *, write=False):
    cfg = db.config["source"]
    if cfg.get("internal"):
        from .mysql_internal import internal_source
        with internal_source(db, write) as source:
            yield source
        return
    try:
        if cfg["driver"] == "postgresql":
            import psycopg
            errors = (psycopg.Error,)
        elif cfg["driver"] == "oracle":
            import oracledb
            errors = (oracledb.Error,)
        elif cfg["driver"] in ("mysql-odbc", "sqlserver"):
            import pyodbc
            errors = (pyodbc.Error,)
        else:
            errors = (pymysql.MySQLError, sqlite3.Error)
    except ImportError as exc:
        raise Fault(503, "source-driver-missing") from exc
    try:
        with closing(connect(cfg)) as conn:
            source = Source(cfg, conn)
            source.begin(write)
            yield source
            conn.commit() if write else conn.rollback()
    except errors as exc:
        state = getattr(exc, "sqlstate", None) or str(exc.args[0] if exc.args else "")
        if state.startswith("23") or isinstance(exc, (sqlite3.IntegrityError, pymysql.IntegrityError)):
            raise Fault(409, "source-constraint") from exc
        raise Fault(503, "source-unavailable") from exc
    except OSError as exc:
        raise Fault(503, "source-unavailable") from exc
