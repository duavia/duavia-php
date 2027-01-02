from .mysql_catalog import Catalog, Grants, rows
from .mysql_watch import prepare
from .shape import require
from .source_catalog import inspect_source
from .source_db import source_connection


class ExternalCatalog(Catalog):
    def __init__(self, db, *, installing=False):
        self.db = db.install()
        self.legacy = db.config.get("legacyMysql")
        self.writes = db.config["source"]["writes"]
        with source_connection(db, installing=installing) as source:
            self.tables = inspect_source(source)
            prepare(db, source)
            self.dialect = source.dialect
        self.repeatable = True
        self.installed = {} if self.legacy else {x["name"]: x["ddl"] for x in rows(self.db, """
            SELECT TABLE_NAME AS name,VIEW_DEFINITION AS ddl FROM information_schema.VIEWS
            WHERE TABLE_SCHEMA=DATABASE()""")}

    def table(self, name):
        require(name in self.tables, "missing-table-" + name)
        return self.tables[name]

    def privileges(self, shape):
        grants = Grants(self.db)
        if not self.legacy:
            grants.check("ixl_evt_" + shape.key, "CREATE VIEW", "SHOW VIEW", "DROP")
        grants.check("ixl_source_rows", "SELECT", "INSERT", "DELETE")
        if set(shape.operations).intersection(("create", "update", "delete")):
            require(self.writes and not any(self.table(t)["readOnly"] for t in shape.tables), "source-read-only")

    def indexed(self, table, cols, unique=False, cover=()):
        return super().indexed(table, cols, unique)


def receipt_ddl(source):
    text = "TEXT"
    suffix = ""
    if source.mysql:
        text = "LONGTEXT"
        suffix = " ENGINE=InnoDB"
        if source.legacy and source.query("SELECT VERSION() AS v")[0]["v"].startswith("4.0."):
            suffix = " TYPE=InnoDB"
    elif source.oracle:
        text = "CLOB"
    elif source.mssql:
        text = "varchar(max)"
    return f"CREATE TABLE ixl_receipts (request_id VARCHAR(96) PRIMARY KEY, payload {text} NOT NULL)" + suffix


def source_plan(db, plan):
    cfg = db.config.get("source")
    if not cfg:
        return
    with source_connection(db, installing=True) as source:
        tables = inspect_source(source)
        prepare(db, source)
        plan["source"] = dict(driver=cfg["driver"], tables=list(tables))
        if not cfg["writes"] or cfg.get("internal"):
            return
        if db.ready() or db.exists("source-installed"):
            source.query("SELECT request_id,payload FROM ixl_receipts WHERE 1=0")
        else:
            plan["source"]["ddl"] = receipt_ddl(source)
            plan["ddl"].append(plan["source"]["ddl"])


def install_source(db, plan):
    statement = plan.get("source", {}).get("ddl")
    if statement:
        with source_connection(db, write=True, installing=True) as source:
            source.change(statement)
        db.save("source-installed", "1")
