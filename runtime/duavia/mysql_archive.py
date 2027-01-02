from contextlib import closing
import json
import re
import sys
from .db import Db, Fault
from .install_schema import definitions
from .mysql_catalog import rows
from .mysql_session import connect
from .shape import quote, require


def literal(value):
    if value is None:
        return "NULL"
    if not value:
        return "''"
    require(len(value) % 2 == 0 and re.fullmatch(r"[a-fA-F0-9]+", value), "backup-data")
    return "CONCAT('',X'" + value + "')"


def dump(conn, table, stream):
    name = quote(table)
    fields = rows(conn, "SHOW COLUMNS FROM " + name)
    require(fields, "backup-columns")
    columns = [quote(item["Field"]) for item in fields]
    read = ",".join(f"HEX(CONCAT('',{col})) AS c{i}" for i, col in enumerate(columns))
    start = f"INSERT INTO {name} ({','.join(columns)}) VALUES ("
    offset = 0
    while True:
        batch = rows(conn, f"SELECT {read} FROM {name} LIMIT {offset},64")
        for record in batch:
            values = ",".join(literal(record["c" + str(i)]) for i in range(len(columns)))
            stream.write((start + values + ");\n").encode("ascii"))
        if len(batch) < 64:
            return
        offset += len(batch)


def restore(conn, tables, stream):
    schema = definitions(conn.mysql_version)
    with closing(conn.raw.cursor()) as cur:
        for table in tables:
            cur.execute(schema[table].replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ", 1))
        conn.begin()
        try:
            for table in reversed(tables):
                cur.execute("DELETE FROM " + quote(table))
            names = {quote(table) for table in tables}
            for data in stream:
                text = data.decode("ascii")
                head, sep, values = text.partition(") VALUES (")
                require(sep and text.endswith(");\n") and head.startswith("INSERT INTO "), "backup-data")
                table, _, columns = head[12:].partition(" (")
                require(table in names and re.fullmatch(r"\x60\w+\x60(?:,\x60\w+\x60)*", columns), "backup-data")
                for value in values[:-3].replace("CONCAT('',X'", "X'").split(","):
                    if value not in ("NULL", "''"):
                        require(len(value) % 2 == 0 and re.fullmatch(r"X'[a-fA-F0-9]+'\)", value), "backup-data")
                cur.execute(text[:-2])
                require(cur.rowcount == 1, "restore-data")
            conn.commit()
        except BaseException:
            conn.rollback()
            raise


def archive():
    request = json.loads(sys.stdin.buffer.readline())
    with closing(Db()) as db:
        cfg = db.config
        target = request["target"]
        require(cfg.get("legacyMysql") and db.exists("paused") and cfg["database"] == target["database"], "backup-target")
        if "mysqlSocket" in target:
            for field in ("host", "port", "mysqlCa", "mysqlDsn"):
                cfg.pop(field, None)
        else:
            cfg.pop("mysqlSocket", None)
        cfg.update(target)
        if request.get("ca") and not cfg.get("mysqlDsn"):
            cfg["mysqlCa"] = request["ca"]
        tables = request["tables"]
        require(len(tables) == len(set(tables)) and set(tables) == set(definitions(cfg["mysqlVersion"])), "backup-schema")
        with closing(connect(db, request["auth"])) as conn:
            require(rows(conn, "SELECT DATABASE() AS db")[0]["db"] == target["database"], "backup-target")
            if request["restore"]:
                restore(conn, tables, sys.stdin.buffer)
            else:
                with db._tx(conn):
                    for table in tables:
                        dump(conn, table, sys.stdout.buffer)


if __name__ == "__main__":
    try:
        archive()
    except Fault as problem:
        raise SystemExit(problem.code) from None
    except Exception:
        raise SystemExit("mysql-archive") from None
