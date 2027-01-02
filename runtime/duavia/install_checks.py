import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
import pymysql
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from .capture import Capture
from .db import Fault
from .mysql_catalog import rows, Grants
from .shape import require
from .source_sqlserver import sqlserver_credentials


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
        require(isinstance(data.get(k), str) and data[k] and "\0" not in data[k],
                "source-credentials" if k in ("user", "password") else "source-config")
        cfg[k] = data[k]
    require(re.fullmatch(r"[a-zA-Z0-9._:-]{1,253}", cfg["host"])
            and re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", cfg["database"]), "source-host")
    require(type(data["port"]) is int and 0 < data["port"] < 65536, "source-port")
    ca = data.get("ca") or ""
    require(type(ca) is str and (not ca or "BEGIN CERTIFICATE" in ca), "source-ca")
    return dict(cfg, port=data["port"], ca=ca)


def credentials(user):
    require(type(user) is dict and all(isinstance(user.get(k), str) and user[k] for k in ("user", "password")),
            "invalid-credentials")
    return {"user": user["user"], "password": user["password"]}


def origin(value):
    require(type(value) is str, "invalid-origin")
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError as error:
        raise Fault(422, "invalid-origin") from error
    host = url.hostname
    require(value == "https://" + url.netloc and url.username is None and host and "." in host and len(host) <= 253
            and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part) for part in host.split("."))
            and url.netloc.split(":")[0].lower() == host and not url.netloc.endswith(":") and port != 0,
            "invalid-origin")
    return host, "https://" + host + (f":{port}" if port and port != 443 else "")


def certificate(payload, host):
    try:
        pem, key = payload["certificate"].encode(), payload["privateKey"].encode()
        cert = x509.load_pem_x509_certificate(pem)
        private = serialization.load_pem_private_key(key, password=None)
        names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
    except (ValueError, KeyError, TypeError, AttributeError, x509.ExtensionNotFound) as err:
        raise Fault(422, "invalid-certificate") from err
    fmt = (serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    require(private.public_key().public_bytes(*fmt) == cert.public_key().public_bytes(*fmt), "certificate-key")
    require(cert.not_valid_before_utc <= datetime.now(timezone.utc) < cert.not_valid_after_utc, "certificate-expired")
    accepted = {d.lower() for d in names}
    require(host in accepted or "*." + host.split(".", 1)[1] in accepted, "certificate-host")


def configuration(payload):
    options = {k: payload.get(k) for k in ("language", "adminOrigin", "apiOrigin", "database", "serverId")}
    require(options["language"] in ("en", "ro", "de", "fr", "it", "es"), "language")
    admin, options["adminOrigin"] = origin(options["adminOrigin"])
    api, options["apiOrigin"] = origin(options["apiOrigin"])
    require(admin != api, "separate-origins")
    certificate(payload, admin)
    require(type(options["serverId"]) is int and 0 < options["serverId"] < 2**32, "invalid-port-or-id")
    require(type(options["database"]) is str and re.fullmatch(r"[a-zA-Z0-9._-]{1,57}", options["database"]), "mysql-host")
    if "mysqlSocket" in payload:
        require(not any(k in payload for k in ("host", "port", "mysqlCa", "mysqlDsn")), "mysql-socket")
        path = payload["mysqlSocket"]
        require(type(path) is str and path.startswith("/") and path.split("/")[-1] not in ("", ".", "..")
                and not any(c in path for c in "\0\r\n;") and len(path.encode()) <= 107, "mysql-socket")
        try:
            require(Path(path).is_socket(), "mysql-socket")
        except OSError as exc:
            raise Fault(422, "mysql-socket") from exc
        options["mysqlSocket"] = path
    else:
        options.update({k: payload.get(k) for k in ("host", "port", "mysqlCa")})
        require(type(options["port"]) is int and 0 < options["port"] < 65536, "invalid-port-or-id")
        require(type(options["host"]) is str and re.fullmatch(r"[a-zA-Z0-9._:-]{1,253}", options["host"]), "mysql-host")
        if options["mysqlCa"]:
            require(isinstance(options["mysqlCa"], str), "mysql-ca")
        if payload.get("mysqlDsn"):
            dsn = payload["mysqlDsn"]
            require(type(dsn) is str and re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", dsn), "mysql-dsn")
            options["mysqlDsn"] = dsn
    accounts = {role: credentials(payload.get(role)) for role in ("install", "runtime", "dml", "cdc")}
    require(len({c["user"] for c in accounts.values()}) == 4, "distinct-logins")
    accounts.pop("install")
    if payload.get("source") is not None:
        options["source"] = source_config(payload["source"])
    return options | accounts


def preflight(db):
    from .mysql_install import inspect_server
    connection = db.install()
    server = inspect_server(db)
    if db.config.get("legacyMysql"):
        Grants(connection).check("*", "CREATE")
        return server
    require(server["binary_log"] and server["bin_format"] == "ROW" and server["row_image"] == "FULL", "binlog-settings")
    require(server["source_id"] and server["source_id"] != db.config["serverId"], "replication-id")
    installer = Grants(connection)
    installer.check("*", "CREATE", "CREATE VIEW", "SHOW VIEW", "TRIGGER", "DROP")
    require(server["trusted_triggers"] or "SUPER" in installer.grants.get("*", set()), "trigger-creation-disabled")
    for role in (db.sql(), db.dml()):
        source = rows(role, "SELECT @@server_uuid AS source_uuid,DATABASE() AS source_db")[0]
        require(source["source_uuid"] == server["source_uuid"] and source["source_db"] == db.config["database"], "mysql-source")
    with pymysql.connect(**Capture(db).connection(), database=db.config["database"],
                         cursorclass=pymysql.cursors.DictCursor) as cdc:
        cdc.mysql_version = db.config["mysqlVersion"]
        privileges = Grants(cdc)
        privileges.check("*", "REPLICATION CLIENT", "REPLICATION SLAVE")
        require(rows(cdc, "SELECT @@server_uuid AS uuid")[0]["uuid"] == server["source_uuid"], "mysql-cdc")
        require(rows(cdc, Capture(db).status_sql()), "binlog-disabled")
        replicas = "SHOW REPLICAS" if db.config["mysqlVersion"] >= 80022 else "SHOW SLAVE HOSTS"
        require(all(int(r["Server_id"]) != db.config["serverId"] for r in rows(cdc, replicas)), "replication-id")
    return server


def access_after_install(db):
    runtime, dml = Grants(db.sql()), Grants(db.dml())
    runtime.check("ixl_scopes", "SELECT")
    runtime.check("ixl_connection_networks", "SELECT", "INSERT", "DELETE")
    runtime.check("ixl_ip_limits", "SELECT", "INSERT", "UPDATE", "DELETE")
    runtime.check("ixl_cdc_offsets", "SELECT", "INSERT", "UPDATE")
    runtime.check("ixl_inbox", "SELECT", "INSERT", "UPDATE")
    runtime.check("ixl_outbox", "SELECT", "UPDATE")
    runtime.check("ixl_initial_exports", "SELECT", "INSERT")
    runtime.check("ixl_rest_mappings", "SELECT", "INSERT", "UPDATE", "DELETE")
    runtime.check("ixl_connector_ids", "SELECT", "INSERT", "UPDATE", "DELETE")
    for table in ("ixl_business_routes", "ixl_business_reviews"):
        runtime.check(table, "SELECT", "INSERT", "UPDATE")
    for table in ("ixl_reconciliations", "ixl_reconciliation_rows", "ixl_source_cdc"):
        runtime.check(table, "SELECT", "INSERT", "UPDATE", "DELETE")
    dml.check("ixl_business_routes", "SELECT")
    dml.check("ixl_business_reviews", "SELECT", "INSERT")
    dml.check("ixl_inbox", "SELECT", "UPDATE")
    if not db.config.get("legacyMysql"):
        dml.check("ixl_write_context", "INSERT", "DELETE")
    dml.check("ixl_identity_map", "SELECT", "INSERT")
    dml.check("ixl_causality", "SELECT", "INSERT", "UPDATE")
    dml.check("ixl_deliveries", "INSERT")
    if "source" in db.config:
        for user in (runtime, dml):
            user.check("ixl_source_rows", "SELECT", "INSERT", "UPDATE", "DELETE")
            user.check("ixl_outbox", "INSERT")
            if db.config.get("legacyMysql"):
                user.check("ixl_causality", "SELECT", "INSERT", "UPDATE")
                user.check("ixl_identity_map", "UPDATE")


@contextmanager
def installation_lock(db):
    if db.ready():
        if not db.exclusive():
            raise Fault(409, "not-exclusive")
        yield
        return
    connection = db.install()
    key = "duavia." + db.config["database"]
    if rows(connection, "SELECT GET_LOCK(%s,0) AS acquired", key)[0]["acquired"] != 1:
        raise Fault(409, "not-exclusive")
    try:
        yield
    finally:
        if connection.open:
            rows(connection, "SELECT RELEASE_LOCK(%s)", key)
