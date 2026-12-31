from .source_catalog import column, foreign_key, index, supported, table, trigger, type_parts


_KINDS = {"character varying": "varchar", "character": "char", "integer": "int",
          "timestamp without time zone": "datetime", "timestamp with time zone": "timestamp",
          "boolean": "bit", "numeric": "decimal"}
_ACTION = {"a": "NO ACTION", "c": "CASCADE", "r": "RESTRICT", "d": "SET DEFAULT", "n": "SET NULL"}


def _column(r):
    base, dims = type_parts(r["declaration"])
    kind = _KINDS.get(base, base)
    sql = r["declaration"]
    length = precision = scale = fraction = collation = None
    if kind in ("varchar", "char", "text"):
        length = dims[0] if dims else 1073741823
        collation = r["collation_name"]
        if r["deterministic"]:
            collation += "_bin"
    elif base == "boolean":
        sql = "bit(1)"
    elif kind == "decimal":
        precision = dims[0] if dims else 65
        scale = dims[1] if len(dims) == 2 else 0 if dims else None
        if scale is not None and scale < 0:
            precision, scale = precision - scale, 0
    elif kind in ("datetime", "timestamp"):
        fraction = dims[0] if dims else 6
    elif kind in ("smallint", "int", "bigint"):
        precision, scale = {"smallint": 16, "int": 32, "bigint": 64}[kind], 0
    default = r["default_value"]
    auto = r["identity_col"] or bool(default and default.startswith("nextval("))
    return column(r["col"], kind, sql, r["nullable"], None if r["generated"] else default,
                  length=length, precision=precision, scale=scale, fraction=fraction,
                  collation=collation, generated=r["generated"], auto=auto)


def postgres_catalog(source):
    tables = {}
    for r in source.query("""
        SELECT c.relname AS tbl,a.attname AS col,format_type(a.atttypid,a.atttypmod) AS declaration,
               NOT a.attnotnull AS nullable,a.attidentity<>'' AS identity_col,a.attgenerated<>'' AS generated,
               pg_get_expr(d.adbin,d.adrelid) AS default_value,l.collname AS collation_name,
               l.collisdeterministic AS deterministic
        FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
        LEFT JOIN pg_catalog.pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum
        LEFT JOIN pg_catalog.pg_collation l ON l.oid=a.attcollation
        WHERE c.relnamespace=quote_ident(current_schema())::regnamespace AND c.relkind IN ('r','p')
          AND NOT c.relispartition AND a.attnum>0 AND NOT a.attisdropped AND has_table_privilege(c.oid,'SELECT')
        ORDER BY c.relname,a.attnum
    """):
        name = r["tbl"]
        if supported(name):
            if name not in tables:
                tables[name] = table(name, "PostgreSQL")
            tables[name]["columns"].append(_column(r))
    for r in source.query("""
        SELECT c.relname AS tbl,idx.relname AS idx_name,i.indisprimary AS primary_key,
               i.indisunique AS unique_key,a.attname AS col,
               i.indpred IS NOT NULL OR i.indexprs IS NOT NULL OR NOT i.indisvalid AS partial
        FROM pg_catalog.pg_index i
        JOIN pg_catalog.pg_class c ON c.oid=i.indrelid
        JOIN pg_catalog.pg_class idx ON idx.oid=i.indexrelid
        CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(num,pos)
        LEFT JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid AND a.attnum=k.num
        WHERE c.relnamespace=quote_ident(current_schema())::regnamespace AND k.pos<=i.indnkeyatts
        ORDER BY c.relname,idx.relname,k.pos
    """):
        if r["tbl"] in tables:
            index(tables[r["tbl"]], "PRIMARY" if r["primary_key"] else r["idx_name"],
                  r["col"], r["unique_key"], r["partial"])
    for r in source.query("""
        SELECT parent.relname AS tbl,k.conname AS fk,a.attname AS col,b.attname AS ref,
               child.relname AS target,child.relnamespace=parent.relnamespace AS same_schema,
               k.confupdtype AS update_rule,k.confdeltype AS delete_rule
        FROM pg_catalog.pg_constraint k
        JOIN pg_catalog.pg_class parent ON parent.oid=k.conrelid
        JOIN pg_catalog.pg_class child ON child.oid=k.confrelid
        CROSS JOIN LATERAL unnest(k.conkey,k.confkey) WITH ORDINALITY AS keypair(src,dest,pos)
        JOIN pg_catalog.pg_attribute a ON a.attrelid=parent.oid AND a.attnum=keypair.src
        JOIN pg_catalog.pg_attribute b ON b.attrelid=child.oid AND b.attnum=keypair.dest
        WHERE k.contype='f' AND parent.relnamespace=quote_ident(current_schema())::regnamespace
        ORDER BY parent.relname,k.conname,keypair.pos
    """):
        if r["tbl"] in tables:
            foreign_key(tables[r["tbl"]], r["fk"], r["col"], r["target"], r["ref"],
                        _ACTION[r["update_rule"]], _ACTION[r["delete_rule"]], r["same_schema"])
    for r in source.query("""
        SELECT event_object_table AS tbl,trigger_name,event_manipulation,action_timing
        FROM information_schema.triggers WHERE event_object_schema=current_schema()
        ORDER BY event_object_table,action_timing,event_manipulation,action_order,trigger_name
    """):
        if r["tbl"] in tables:
            trigger(tables[r["tbl"]], r["trigger_name"], r["event_manipulation"], r["action_timing"])
    return tables
