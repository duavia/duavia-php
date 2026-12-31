import re
from .shape import require


def supported(name):
    return bool(isinstance(name, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,63}", name)
                and not name.lower().startswith("ixl_"))


def table(name, engine, read_only=False):
    return dict(name=name, engine=engine, readOnly=read_only, columns=[], indexes=[], foreignKeys=[], triggers=[])


def column(name, kind, sql_type, nullable, default=None, *, length=None, precision=None, scale=None,
           fraction=None, collation=None, auto=False, generated=False):
    return dict(name=name, type=kind, sqlType=sql_type, nullable=bool(nullable), generated=bool(generated),
                autoIncrement=bool(auto), defaultValue=None if default is None else str(default),
                length=length, precision=precision, scale=scale, collationName=collation, fraction=fraction)


def index(table, name, column, unique, partial=False):
    indexes = table["indexes"]
    if not indexes or indexes[-1]["name"] != name:
        indexes.append(dict(name=name, columns=[], unique=bool(unique)))
    entry = indexes[-1]
    if column is not None:
        entry["columns"].append(column)
    if partial or column is None:
        entry["partial"] = True


def foreign_key(table, name, column, target, reference, update, delete, local=True):
    keys = table["foreignKeys"]
    if not keys or keys[-1]["name"] != name:
        keys.append(dict(name=name, columns=[], target=target, references=[], localSchema=bool(local), local=bool(local),
                         onUpdate=update.replace("_", " ").upper(), onDelete=delete.replace("_", " ").upper()))
    keys[-1]["columns"].append(column)
    keys[-1]["references"].append(reference)


def trigger(table, name, event, timing):
    items = table["triggers"]
    position = 1 + sum(t["event"] == event and t["timing"] == timing for t in items)
    items.append(dict(name=name, event=event, timing=timing, position=position))


def type_parts(declaration):
    base, _, suffix = declaration.lower().partition("(")
    dimensions, _, tail = suffix.partition(")")
    values = [int(n) for n in dimensions.split(",") if n.strip().lstrip("-").isdigit()]
    return " ".join((base + " " + tail).split()), values


def inspect_source(source):
    if source.dialect == "oracle":
        from .source_oracle import oracle_catalog
        return oracle_catalog(source)
    if source.dialect == "sqlserver":
        from .source_sqlserver import sqlserver_catalog
        return sqlserver_catalog(source)
    if source.dialect == "postgresql":
        from .source_postgres import postgres_catalog
        return postgres_catalog(source)
    if source.dialect == "sqlite":
        from .source_sqlite import sqlite_catalog
        return sqlite_catalog(source)
    require(source.dialect in ("mysql", "mariadb"), "unsupported-source")
    from .source_mysql import mysql_catalog
    return mysql_catalog(source)
