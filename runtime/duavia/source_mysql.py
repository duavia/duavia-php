import re
from .shape import require
from .source_catalog import column, foreign_key, index, supported, table, trigger, type_parts


_TEXT = {"tinytext": 255, "text": 65535, "mediumtext": 16777215, "longtext": 4294967295}
_PRECISION = {"tinyint": 3, "smallint": 5, "mediumint": 7, "int": 10, "bigint": 19}


def _column(row):
    sql = row["type"].lower()
    base, dims = type_parts(sql)
    kind = base.split()[0]
    extra = (row["extra"] or "").lower()
    length = _TEXT.get(kind)
    precision = scale = fraction = None
    if kind in ("varchar", "char"):
        length = dims[0] if dims else 1
    elif kind in ("numeric", "decimal"):
        kind = "decimal"
        precision = dims[0] if dims else 10
        scale = dims[1] if len(dims) == 2 else 0
    elif kind in _PRECISION:
        precision = _PRECISION[kind] + int("unsigned" in base and kind in ("mediumint", "bigint"))
        scale = 0
        if "unsigned" in base and not sql.endswith(" unsigned"):
            sql = sql.split(" unsigned")[0] + " unsigned"
    elif kind in ("datetime", "timestamp"):
        fraction = dims[0] if dims else 0
    elif kind in ("bool", "boolean"):
        kind, sql = "bit", "bit(1)"
    collation = row.get("collation")
    if not collation and length is not None and "binary" in base:
        collation = "mysql_bin"
    generated = any(flag in extra for flag in ("virtual", "stored", "persistent"))
    return column(row["field"], kind, sql, row["null"] == "YES", row["default"], length=length,
                  precision=precision, scale=scale, fraction=fraction, collation=collation,
                  generated=generated, auto="auto_increment" in extra)


def _indexes(source, item, identifier):
    records = source.query("SHOW INDEX FROM " + identifier)
    for r in sorted(records, key=lambda x: (x["key_name"], int(x["seq_in_index"]))):
        partial = (r.get("sub_part") is not None or r.get("visible") == "NO" or r.get("ignored") == "YES"
                   or r.get("index_type") in ("SPATIAL", "FULLTEXT"))
        index(item, r["key_name"], r["column_name"], not int(r["non_unique"]), partial)


def _foreign_keys(source, tables):
    for row in source.query("""
        SELECT k.TABLE_NAME AS tbl,k.CONSTRAINT_NAME AS fk,k.COLUMN_NAME AS col,k.REFERENCED_TABLE_NAME AS target,
               k.REFERENCED_COLUMN_NAME AS ref,k.REFERENCED_TABLE_SCHEMA=DATABASE() AS same_schema,
               r.UPDATE_RULE AS update_rule,r.DELETE_RULE AS delete_rule
        FROM information_schema.KEY_COLUMN_USAGE k JOIN information_schema.REFERENTIAL_CONSTRAINTS r
          ON r.CONSTRAINT_SCHEMA=k.CONSTRAINT_SCHEMA AND r.CONSTRAINT_NAME=k.CONSTRAINT_NAME AND r.TABLE_NAME=k.TABLE_NAME
        WHERE k.TABLE_SCHEMA=DATABASE() ORDER BY k.TABLE_NAME,k.CONSTRAINT_NAME,k.ORDINAL_POSITION
    """):
        if row["tbl"] in tables:
            foreign_key(tables[row["tbl"]], row["fk"], row["col"], row["target"], row["ref"],
                        row["update_rule"], row["delete_rule"], int(row["same_schema"]))


_NAME = r'(?:"[^"]+"|\x60[^\x60]+\x60|[\w$]+)'
_FK = re.compile(
    rf'^\s*(?:CONSTRAINT\s+({_NAME})\s+)?FOREIGN KEY\s*(?:{_NAME}\s*)?\(([^)]+)\)\s+'
    rf'REFERENCES\s+(?:({_NAME})\.)?({_NAME})\s*\(([^)]+)\)([^,\n]*)', re.I | re.M)
_RULE = re.compile(r"ON\s+(UPDATE|DELETE)\s+(RESTRICT|CASCADE|SET NULL|NO ACTION|SET DEFAULT)")


def _legacy_keys(source, item, identifier, database):
    ddl = source.query("SHOW CREATE TABLE " + identifier)[0]["create table"]
    for n, match in enumerate(_FK.finditer(ddl)):
        name, left, schema, target, right, actions = match.groups()
        rules = dict(_RULE.findall(actions.upper()))
        local = not schema or schema.strip('"\x60') == database
        columns, references = left.split(","), right.split(",")
        require(len(columns) == len(references), "invalid-reference")
        for col, ref in zip(columns, references):
            foreign_key(item, (name or f"fk_{n}").strip('"\x60'), col.strip(' "\x60'), target.strip('"\x60'),
                        ref.strip(' "\x60'), rules.get("UPDATE", "RESTRICT"), rules.get("DELETE", "RESTRICT"), local)


def mysql_catalog(source):
    info = source.query("SELECT VERSION() AS server_version, DATABASE() AS dbname")[0]
    version = tuple(int(v) for v in re.findall(r"\d+", info["server_version"])[:3])
    source.mysql_version = sum(n * f for n, f in zip(version, (10000, 100, 1)))
    source.mysql_database = info["dbname"]
    modern_keys = not source.legacy and version >= (5, 1, 10)
    query = "SHOW FULL COLUMNS FROM " if version >= (4, 1) else "SHOW COLUMNS FROM "
    tables = {}
    for status in sorted(source.query("SHOW TABLE STATUS"), key=lambda s: s["name"]):
        name = status["name"]
        engine = status.get("engine", status.get("type"))
        if not engine or not supported(name) or status.get("comment") == "SEQUENCE":
            continue
        if source.internal and engine.lower() != "innodb":
            continue
        identifier = source.quote(name)
        item = table(name, engine, engine.lower() != "innodb")
        item["columns"] = [_column(row) for row in source.query(query + identifier)]
        _indexes(source, item, identifier)
        if not modern_keys and not item["readOnly"]:
            _legacy_keys(source, item, identifier, info["dbname"])
        tables[name] = item
    if modern_keys:
        _foreign_keys(source, tables)
    if version >= (5, 0, 10):
        for r in source.query("SHOW TRIGGERS"):
            if r["table"] in tables:
                trigger(tables[r["table"]], r["trigger"], r["event"], r["timing"])
    return tables
