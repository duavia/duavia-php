import hashlib
import re
from .db import Fault
from .mysql_catalog import rows
from .shape import require


def source_uuid(cfg):
    endpoint = "unix:" + cfg["mysqlSocket"] if "mysqlSocket" in cfg else f"{cfg['host']}:{cfg['port']}"
    name = endpoint + "/" + cfg["database"]
    return hashlib.md5(name.encode()).hexdigest()


def inspect_server(db):
    cfg = db.config
    connection = db.install()
    server = rows(connection, "SELECT VERSION() AS release_name, DATABASE() AS dbname")[0]
    server.update(mysqlVersion=cfg["mysqlVersion"], legacyMysql=cfg["legacyMysql"])
    if cfg["legacyMysql"]:
        for role in (db.sql(), db.dml()):
            identity = rows(role, "SELECT VERSION() AS release_name, DATABASE() AS dbname")[0]
            require(all(server[key] == value for key, value in identity.items()), "mysql-source")
        engine = "ENGINE" if cfg["mysqlVersion"] >= 40100 else "TYPE"
        server.update(source_uuid=source_uuid(cfg), binary_log=False, bin_format="outbox",
                      row_image="FULL", isolation_level="REPEATABLE-READ", engine=engine)
        return server
    variables = {item["Variable_name"].lower(): item["Value"] for item in rows(connection, """
        SHOW GLOBAL VARIABLES WHERE Variable_name IN ('server_id','server_uuid','binlog_format','binlog_row_image',
        'log_bin','transaction_isolation','log_bin_trust_function_creators')""")}
    modern = cfg["mysqlVersion"] >= 90000
    require(variables.get("server_uuid"), "mysql-source")
    server.update(binary_log=variables["log_bin"] == "ON", bin_format=variables.get("binlog_format", "ROW" if modern else None),
                  row_image=variables.get("binlog_row_image", "FULL" if modern else None), source_id=int(variables["server_id"]),
                  source_uuid=variables["server_uuid"], isolation_level=variables["transaction_isolation"],
                  trusted_triggers=variables.get("log_bin_trust_function_creators", "ON" if modern else None) == "ON")
    return server


def legacy_grants(conn):
    database = rows(conn, "SELECT DATABASE() AS db")[0]["db"]
    if conn.mysql_version < 40102:
        account = rows(conn, "SELECT CURRENT_USER() AS account")[0]["account"]
        user, _, host = account.rpartition("@")
        require(host and not any(c in user + host for c in ("'", "\\", "\0")), "invalid-credentials")
        statements = rows(conn, f"SHOW GRANTS FOR '{user}'@'{host}'")
    else:
        statements = rows(conn, "SHOW GRANTS")
    result = {}
    for entry in statements:
        text = next(iter(entry.values()))
        match = re.match(r"GRANT (.+?) ON (.+?) TO ", text, re.I)
        if not match:
            continue
        schema, _, table = match[2].replace(chr(96), "").replace("\\_", "_").rpartition(".")
        if schema not in (database, "*"):
            continue
        permissions = (p.strip().upper() for p in match[1].split(","))
        result.setdefault(table, set()).update("ALL PRIVILEGES" if p == "ALL" else p for p in permissions)
    return result


def legacy_tables(conn):
    return {entry["Name"] for entry in rows(conn, "SHOW TABLE STATUS")
            if entry["Name"].lower().startswith("ixl_") and entry.get("Engine", entry.get("Type"))}


def legacy_schema(text, version):
    if version < 40100:
        return text.replace("ENGINE=InnoDB DEFAULT CHARSET=latin1", "TYPE=InnoDB")
    charset = "utf8mb4" if version >= 50503 else "utf8"
    return text.replace("TEXT", "TEXT CHARACTER SET " + charset)


def verify_legacy(conn, key, observed, expected_columns):
    fields = rows(conn, "SHOW COLUMNS FROM " + chr(96) + key + chr(96))
    actual = [r["Field"] for r in fields]
    if not observed or not re.search(r"\b(?:TYPE|ENGINE)=InnoDB\b", observed, re.I) or actual != expected_columns:
        raise Fault(409, "table-definition-" + key)
