from functools import partial

from pymysql.err import MySQLError

from .db import Fault
from .identities import as_str, parse_field
from .mysql_catalog import rows
from .shape import path, quote, require, source_name
from .shape_checks import INT, TEXT
from .source_db import source_connection


def lookup_rows(db, table, column, reference, value):
    def query(identifier, top="", suffix=" LIMIT 2"):
        key, label = identifier(reference), identifier(column)
        return (f"SELECT {top}{key} AS owner_key,{label} AS owner_label "
                f"FROM {identifier(table)} WHERE {label}=%s{suffix}")

    if "source" not in db.config:
        return rows(db.install(), query(quote), value)
    with source_connection(db) as source:
        if source.mssql:
            sql = query(source.quote, "TOP (2) ", "")
        elif source.oracle:
            sql = query(source.quote, suffix=" FETCH FIRST 2 ROWS ONLY")
        else:
            sql = query(source.quote)
        return source.query(sql, value)


def integer(value):
    require(value.isascii() and value.isdigit() and len(value) <= 20 and str(int(value)) == value, "partner-owner")
    return int(value)


def lookup_key(db, catalog, spec, partner):
    parent, local = path(spec["source"])
    table, label = path(spec["lookup"])
    source_name(table)
    links = [fk for fk in catalog.table(parent)["foreignKeys"] if fk["localSchema"] and
             fk["columns"] == [local] and fk["target"] == table and len(fk["references"]) == 1]
    require(len(links) == 1, "partner-owner")
    reference = links[0]["references"][0]
    require(catalog.indexed(table, [reference], True), "partner-owner")
    left, right = catalog.col(parent, local), catalog.col(table, reference)
    require(left["sqlType"] == right["sqlType"] and left["collationName"] == right["collationName"], "partner-owner")
    kind = catalog.col(table, label)["type"]
    require(kind in TEXT or kind in INT, "partner-owner")
    value = integer(partner) if kind in INT else partner
    matches = lookup_rows(db, table, label, reference, value)
    require(len(matches) == 1 and str(as_str(matches[0]["owner_label"])) == partner, "partner-owner")
    key = as_str(matches[0]["owner_key"])
    require(key is not None, "partner-owner")
    return str(key)


def resolve(db, spec, partner, shape, catalog):
    field = shape.fields["duaviaOwner"]
    try:
        value = lookup_key(db, catalog, spec, partner) if spec["lookup"] else partner
        require(value and value.strip() == value and value.isprintable(), "partner-owner")
        if field["type"] == "integer":
            value = integer(value)
        return dict(field=field["key"], op="eq", value=parse_field(field, value))
    except (Fault, MySQLError) as exc:
        raise Fault(422, "partner-owner") from exc


def resolver(db, definition, partner, spec):
    require(type(spec) is dict and set(spec) == {"mode", "source", "lookup"}
            and all(isinstance(v, str) for v in spec.values()), "partner-owner")
    private = [field for field in definition["fields"] if field.get("internal") is True]
    if spec == dict(mode="all", source="", lookup=""):
        require(not private, "partner-owner")
        return None
    require(spec["mode"] == "own" and spec["source"] and len(private) == 1 and
            private[0]["key"] == "duaviaOwner" and private[0]["source"] == spec["source"], "partner-owner")
    if spec["lookup"]:
        require(all(f["source"] != spec["lookup"] for f in definition["fields"] if f["key"] != "id"), "partner-owner")
    return partial(resolve, db, spec, partner)
