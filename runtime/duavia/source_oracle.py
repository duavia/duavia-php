from .source_catalog import column, foreign_key, index, supported, table, trigger, type_parts


_CHARACTERS = {"CHAR": "char", "NCHAR": "char", "VARCHAR2": "varchar", "NVARCHAR2": "varchar"}


def _column(row):
    sql = row["data_type"]
    kind = sql.lower()
    precision = int(row["data_precision"]) if row["data_precision"] is not None else None
    scale = int(row["data_scale"]) if row["data_scale"] is not None else None
    length = fraction = collation = None
    if row["data_type_owner"]:
        sql = row["data_type_owner"] + "." + sql
        kind = "object"
    elif sql in _CHARACTERS:
        kind = _CHARACTERS[sql]
        length = int(row["char_length"])
        unit = "" if sql.startswith("N") else (" CHAR" if row["char_used"] == "C" else " BYTE")
        sql = f"{sql}({length}{unit})"
        collation = row["collation"]
        if collation == "BINARY":
            collation = "oracle_bin"
    elif sql in ("CLOB", "NCLOB"):
        kind, length, collation = "longtext", 4294967295, row["collation"]
    elif sql == "NUMBER" and scale is None:
        kind = "decimal"
    elif sql == "NUMBER":
        sql = f"NUMBER({precision or '*'},{scale})"
        precision = precision or 38
        if scale == 0 and precision <= 18:
            kind = "int" if precision <= 9 else "bigint"
        elif 0 <= scale <= 65:
            kind = "decimal"
    elif sql == "DATE":
        kind, fraction = "datetime", 0
    elif sql.startswith("TIMESTAMP"):
        base, dims = type_parts(sql)
        fraction = dims[0] if dims else 6
        scale = None
        if fraction <= 6:
            kind = "datetime" if base == "timestamp" else "timestamp"
    elif sql == "BOOLEAN":
        kind, sql = "bit", "bit(1)"
    generated = row["virtual_column"] == "YES"
    return column(row["column_name"], kind, sql, row["nullable"] == "Y",
                  None if generated else row["data_default"], length=length, precision=precision,
                  scale=scale, fraction=fraction, collation=collation, generated=generated,
                  auto=row["identity_column"] == "YES")


def _indexes(source, tables, columns):
    backing = set()
    for r in source.query("""
        SELECT c.table_name,c.constraint_type,c.constraint_name,c.index_name,k.column_name
        FROM user_constraints c JOIN user_cons_columns k ON k.constraint_name=c.constraint_name
        WHERE c.constraint_type IN ('P','U') AND c.status='ENABLED' AND c.validated='VALIDATED'
        ORDER BY c.table_name,c.constraint_name,k.position
    """):
        name = r["table_name"]
        if name in tables:
            key = "PRIMARY" if r["constraint_type"] == "P" else r["constraint_name"]
            col = r["column_name"]
            index(tables[name], key, col if col in columns[name] else None, True)
            backing.add((name, r["index_name"]))
    for r in source.query("""
        SELECT i.table_name,i.index_name,i.index_type,i.uniqueness,i.status,i.visibility,i.indexing,k.column_name
        FROM user_indexes i JOIN user_ind_columns k ON k.index_name=i.index_name AND k.table_name=i.table_name
        WHERE i.table_owner=USER ORDER BY i.table_name,i.index_name,k.column_position
    """):
        name, key = r["table_name"], r["index_name"]
        if name in tables and (name, key) not in backing:
            partial = (r["index_type"] not in ("NORMAL", "NORMAL/REV", "IOT - TOP")
                       or r["status"] == "UNUSABLE" or r["visibility"] != "VISIBLE" or r["indexing"] == "PARTIAL")
            col = r["column_name"]
            index(tables[name], key, col if col in columns[name] else None, r["uniqueness"] == "UNIQUE", partial)


def _references(source, tables, columns):
    keys = {}
    for r in source.query("""
        SELECT c.table_name,c.constraint_name,k.column_name,c.delete_rule,
               p.table_name AS target,p.column_name AS ref,CASE WHEN c.r_owner=USER THEN 1 ELSE 0 END AS same_schema
        FROM user_constraints c JOIN user_cons_columns k ON k.constraint_name=c.constraint_name
        JOIN all_cons_columns p ON p.owner=c.r_owner AND p.constraint_name=c.r_constraint_name AND p.position=k.position
        WHERE c.constraint_type='R' AND c.status='ENABLED' AND c.validated='VALIDATED'
        ORDER BY c.table_name,c.constraint_name,k.position
    """):
        if r["table_name"] in tables:
            keys.setdefault((r["table_name"], r["constraint_name"]), []).append(r)
    for (name, key), rows in keys.items():
        target, local = rows[0]["target"], bool(rows[0]["same_schema"])
        if not supported(target) or local and target not in tables:
            continue
        if any(r["column_name"] not in columns[name] or not supported(r["ref"])
               or local and r["ref"] not in columns[target] for r in rows):
            continue
        for r in rows:
            foreign_key(tables[name], key, r["column_name"], target, r["ref"], "NO ACTION", r["delete_rule"], local)


def oracle_catalog(source):
    tables = {}
    for r in source.query("""
        SELECT t.table_name,t.read_only FROM user_tables t
        LEFT JOIN user_mviews m ON m.mview_name=t.table_name
        LEFT JOIN user_external_tables x ON x.table_name=t.table_name
        WHERE t.temporary='N' AND t.nested='NO' AND t.secondary='N' AND t.status='VALID'
          AND (t.iot_type IS NULL OR t.iot_type='IOT') AND m.mview_name IS NULL AND x.table_name IS NULL
        ORDER BY t.table_name
    """):
        name = r["table_name"]
        if supported(name):
            tables[name] = table(name, "Oracle", r["read_only"] == "YES")
    columns = {name: set() for name in tables}
    for r in source.query("""
        SELECT table_name,column_name,data_type,data_type_owner,char_length,char_used,data_precision,data_scale,
               nullable,virtual_column,identity_column,collation,data_default
        FROM user_tab_cols WHERE hidden_column='NO' ORDER BY table_name,column_id
    """):
        name = r["table_name"]
        if name in tables and supported(r["column_name"]):
            tables[name]["columns"].append(_column(r))
            columns[name].add(r["column_name"])
    _indexes(source, tables, columns)
    _references(source, tables, columns)
    for r in source.query("""
        SELECT table_name,trigger_name,trigger_type,triggering_event
        FROM user_triggers WHERE base_object_type='TABLE' AND status='ENABLED' AND table_owner=USER
        ORDER BY table_name,trigger_name
    """):
        if r["table_name"] in tables:
            for event in r["triggering_event"].split(" OR "):
                trigger(tables[r["table_name"]], r["trigger_name"], event.strip(), r["trigger_type"].split()[0])
    return tables
