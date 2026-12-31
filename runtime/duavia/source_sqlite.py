import re
from .source_catalog import column, foreign_key, index, supported, table, trigger, type_parts


_KINDS = {"integer": "bigint", "int": "bigint", "int8": "bigint", "int2": "smallint",
          "unsigned big int": "bigint", "bool": "bit", "boolean": "bit", "numeric": "decimal",
          "character": "char", "nchar": "char", "varying character": "varchar", "nvarchar": "varchar",
          "native character": "char", "clob": "text", "timestamp": "datetime"}
_TOKENS = re.compile(r"""--[^\n]*|/\*.*?\*/|'(?:''|[^'])*'|"(?:""|[^"])*"|\x60[^\x60]*\x60|\[[^]]*\]|\w+|[(),]""", re.S)


def _words(sql):
    for token in _TOKENS.finditer(sql):
        word = token[0]
        if not word.startswith(("--", "/*")):
            yield word


def _collations(ddl):
    result = {}
    depth, field, pending = 0, None, False
    for word in _words(ddl):
        if word == "(":
            depth += 1
        elif word == ")":
            depth -= 1
        elif depth == 1:
            if word == ",":
                field, pending = None, False
            elif field is None:
                field = word.strip('"\x60[]\'').lower()
            elif pending:
                result[field] = word.strip('"\x60[]\'').lower()
                pending = False
            else:
                pending = word.upper() == "COLLATE"
    return result


def _column(r, auto, collations):
    base, dims = type_parts(r["type"])
    kind = _KINDS.get(base, base)
    sql = kind
    length = precision = scale = fraction = collation = None
    if kind in ("text", "varchar", "char"):
        length = dims[0] if dims and dims[0] > 0 else 1000000000
        collation = collations.get(r["name"].lower(), "binary")
        if collation == "binary":
            collation = "sqlite_bin"
        sql = f"{kind}({length})"
    elif kind == "decimal":
        precision = dims[0] if dims and dims[0] > 0 else 65
        scale = dims[1] if len(dims) == 2 else 0 if dims else None
        sql = f"decimal({precision},{scale})" if dims else "decimal"
    elif kind == "bit":
        sql = "bit(1)" if base in ("bool", "boolean") or dims == [1] else r["type"].lower()
    elif kind == "datetime":
        fraction = min(6, max(0, dims[0])) if dims else 6
    default = r["dflt_value"]
    if default and default.upper() == "NULL":
        default = None
    return column(r["name"], kind, sql, not auto and not r["notnull"], default, length=length, precision=precision,
                  scale=scale, fraction=fraction, collation=collation, generated=r["hidden"] in (2, 3), auto=auto)


def _indexes(source, item, indexes, alias):
    if alias:
        index(item, "PRIMARY", alias, True)
    for idx in sorted(indexes, key=lambda x: x["name"]):
        name = "PRIMARY" if idx["origin"] == "pk" else idx["name"]
        rows = source.query("SELECT name FROM pragma_index_xinfo(%s,'main') WHERE \"key\"=1 ORDER BY seqno", idx["name"])
        for r in rows:
            index(item, name, r["name"], idx["unique"], idx["partial"])


def _links(source, item, lookup):
    keys = source.query("PRAGMA main.foreign_key_list(" + source.quote(item["name"]) + ")")
    for r in sorted(keys, key=lambda x: (x["id"], x["seq"])):
        target = lookup.get(r["table"].lower())
        reference, local = r["to"], r["from"]
        if target:
            if reference is None:
                pk = next((i["columns"] for i in target["indexes"] if i["name"] == "PRIMARY"), [])
                if r["seq"] < len(pk):
                    reference = pk[r["seq"]]
            else:
                reference = _spelling(target, reference)
        foreign_key(item, f"fk_{r['id']}", _spelling(item, local), target["name"] if target else r["table"],
                    reference, r["on_update"], r["on_delete"], bool(target and reference))


def _spelling(item, value):
    return next((c["name"] for c in item["columns"] if c["name"].lower() == value.lower()), value)


def sqlite_catalog(source):
    tables = {}
    ddl = {r["name"]: r["sql"] for r in source.query("SELECT name,sql FROM main.sqlite_schema WHERE type='table'")}
    for record in sorted(source.query("PRAGMA main.table_list"), key=lambda x: x["name"]):
        name = record["name"]
        if record["type"] != "table" or name.lower().startswith("sqlite_") or not supported(name):
            continue
        identifier = source.quote(name)
        rows = source.query("PRAGMA main.table_xinfo(" + identifier + ")")
        indexes = source.query("PRAGMA main.index_list(" + identifier + ")")
        pk = [c for c in rows if c["pk"]]
        alias = None
        if (len(pk) == 1 and not record["wr"] and pk[0]["type"].upper() == "INTEGER"
                and not any(i["origin"] == "pk" for i in indexes)):
            alias = pk[0]["name"]
        item = table(name, "SQLite")
        collations = _collations(ddl[name])
        item["columns"] = [_column(r, alias == r["name"], collations) for r in rows if r["hidden"] != 1]
        _indexes(source, item, indexes, alias)
        tables[name] = item
    lookup = {name.lower(): item for name, item in tables.items()}
    for item in tables.values():
        _links(source, item, lookup)
    for r in source.query("SELECT tbl_name,name,sql FROM main.sqlite_schema WHERE type='trigger' ORDER BY tbl_name,name"):
        if r["tbl_name"] in tables:
            words = (word.upper() for word in _words(r["sql"]))
            timing = "BEFORE"
            for word in words:
                if word in ("AFTER", "BEFORE"):
                    timing = word
                elif word in ("INSERT", "UPDATE", "DELETE"):
                    trigger(tables[r["tbl_name"]], r["name"], word, timing)
                    break
    return tables
