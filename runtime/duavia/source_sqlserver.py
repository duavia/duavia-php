from .source_catalog import column, foreign_key, index, supported, table, trigger
from .shape import require


_KINDS = {"nvarchar": "varchar", "nchar": "char", "ntext": "text", "numeric": "decimal",
          "smallmoney": "decimal", "money": "decimal", "datetime2": "datetime",
          "smalldatetime": "datetime", "datetimeoffset": "timestamp", "timestamp": "rowversion"}


def sqlserver_credentials(data):
    pair = {key: data.get(key, "") for key in ("user", "password")}
    if all(value == "" for value in pair.values()):
        return {}
    require(all(isinstance(value, str) and value and "\0" not in value for value in pair.values()), "invalid-credentials")
    return pair


def sqlserver_login(cfg):
    if "user" not in cfg:
        return ""
    return ";UID={" + cfg["user"].replace("}", "}}") + "};PWD={" + cfg["password"].replace("}", "}}") + "}"


def _column(r):
    base = r["native_type"].lower()
    kind = _KINDS.get(base, base)
    sql = base
    length = precision = scale = fraction = None
    collation = r["collation_name"]
    if kind in ("varchar", "char", "text"):
        size = r["max_length"]
        large = size == -1 or kind == "text"
        length = (2147483647 if large else size) // (2 if base.startswith("n") else 1)
        if kind != "text":
            sql = base + "(" + ("max" if large else str(length)) + ")"
        if collation and {"BIN", "BIN2"}.intersection(collation.upper().split("_")):
            collation += "_bin"
    elif base == "bit":
        sql = "bit(1)"
    elif kind in ("tinyint", "smallint", "int", "bigint", "decimal"):
        precision, scale = r["digits"], r["decimals"]
        if kind == "tinyint":
            sql = "tinyint unsigned"
        elif kind == "decimal":
            sql = f"{base}({precision},{scale})"
    elif kind in ("datetime", "timestamp"):
        fraction = min(6, r["decimals"])
        sql = f"{base}({r['decimals']})"
    generated = r["computed"] or r["generated"] or kind == "rowversion"
    return column(r["col"], kind, sql, r["nullable"], r["default_value"], length=length, precision=precision,
                  scale=scale, fraction=fraction, collation=collation, generated=generated, auto=r["identity_col"])


def sqlserver_catalog(source):
    tables = {}
    for r in source.query("""
        SELECT t.name AS tbl,c.name AS col,TYPE_NAME(c.system_type_id) AS native_type,
               c.max_length,c.precision AS digits,c.scale AS decimals,c.collation_name,
               c.is_nullable AS nullable,c.is_computed AS computed,c.is_identity AS identity_col,
               COLUMNPROPERTY(t.object_id,c.name,'GeneratedAlwaysType') AS generated,
               OBJECT_DEFINITION(c.default_object_id) AS default_value
        FROM sys.tables t JOIN sys.columns c ON c.object_id=t.object_id
        WHERE SCHEMA_NAME(t.schema_id)=SCHEMA_NAME() AND t.is_ms_shipped=0
        ORDER BY t.name,c.column_id
    """):
        name = r["tbl"]
        if supported(name):
            if name not in tables:
                tables[name] = table(name, "SQL Server")
            tables[name]["columns"].append(_column(r))
    for r in source.query("""
        SELECT t.name AS tbl,i.name AS idx_name,i.is_primary_key,i.is_unique,i.has_filter,
               COL_NAME(x.object_id,x.column_id) AS col
        FROM sys.tables t JOIN sys.indexes i ON i.object_id=t.object_id
        JOIN sys.index_columns x ON x.object_id=i.object_id AND x.index_id=i.index_id
        WHERE SCHEMA_NAME(t.schema_id)=SCHEMA_NAME() AND i.is_disabled=0 AND i.is_hypothetical=0
          AND x.key_ordinal>0 AND x.is_included_column=0
        ORDER BY t.name,i.index_id,x.key_ordinal
    """):
        if r["tbl"] in tables:
            index(tables[r["tbl"]], "PRIMARY" if r["is_primary_key"] else r["idx_name"],
                  r["col"], r["is_unique"], r["has_filter"])
    for r in source.query("""
        SELECT OBJECT_NAME(f.parent_object_id) AS tbl,f.name AS fk,COL_NAME(k.parent_object_id,k.parent_column_id) AS col,
               OBJECT_NAME(f.referenced_object_id) AS target,COL_NAME(k.referenced_object_id,k.referenced_column_id) AS ref,
               CASE WHEN OBJECT_SCHEMA_NAME(f.referenced_object_id)=SCHEMA_NAME() THEN 1 ELSE 0 END AS same_schema,
               f.update_referential_action_desc AS update_rule,f.delete_referential_action_desc AS delete_rule
        FROM sys.foreign_keys f JOIN sys.foreign_key_columns k ON k.constraint_object_id=f.object_id
        WHERE OBJECT_SCHEMA_NAME(f.parent_object_id)=SCHEMA_NAME() AND f.is_disabled=0
        ORDER BY f.parent_object_id,f.object_id,k.constraint_column_id
    """):
        if r["tbl"] in tables:
            foreign_key(tables[r["tbl"]], r["fk"], r["col"], r["target"], r["ref"],
                        r["update_rule"], r["delete_rule"], r["same_schema"])
    for r in source.query("""
        SELECT OBJECT_NAME(t.parent_id) AS tbl,t.name AS trigger_name,t.is_instead_of_trigger,e.type_desc AS event_name
        FROM sys.triggers t JOIN sys.trigger_events e ON e.object_id=t.object_id
        WHERE t.parent_class=1 AND OBJECT_SCHEMA_NAME(t.parent_id)=SCHEMA_NAME() AND t.is_disabled=0
        ORDER BY t.parent_id,e.type_desc,e.is_first DESC,e.is_last,t.name
    """):
        if r["tbl"] in tables:
            trigger(tables[r["tbl"]], r["trigger_name"], r["event_name"],
                    "INSTEAD OF" if r["is_instead_of_trigger"] else "AFTER")
    return tables
