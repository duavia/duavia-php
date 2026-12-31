import json
import re

from .db import Fault
from .inbox import document
from .mcp_tools import cursor, next_cursor, tools, validate
from .mysql_catalog import rows
from .openapi import OpenApi
from .publication import Publication
from .shape import require
from .simulation import simulate


def history(db, client, page):
    limit = min(page["limit"], 50)
    position = cursor(db, client, "portal/history", page.get("cursor"))
    sql = """SELECT d.delivery_id,d.object_key,d.event_id,d.request_id,d.status,d.attempt_no,
             d.created_at,d.updated_at,d.cdc_order,o.operation,o.data,i.operation AS callback
             FROM ixl_deliveries d
             LEFT JOIN ixl_outbox o ON o.scope_id=d.scope_id AND o.event_id=d.event_id
             LEFT JOIN ixl_inbox i ON i.scope_id=d.scope_id AND i.connection_id=d.destination_id AND i.request_id=d.request_id
             WHERE d.scope_id=%s AND d.destination_id=%s"""
    params = list(client)
    if position is not None:
        sql += " AND d.cdc_order<%s"
        params.append(position)
    records = rows(db.sql(), sql + " ORDER BY d.cdc_order DESC LIMIT %s", *params, limit + 1)
    publication = Publication(db)
    items, models = [], {}
    for row in records[:limit]:
        key = row["object_key"]
        if row["request_id"]:
            if not row["callback"] or not publication.access.allowed(*client, key, "inbound", row["callback"]):
                continue
        else:
            if key not in models:
                try:
                    models[key] = publication.access.definition(key)
                except Fault as fault:
                    if fault.status != 404:
                        raise
                    models[key] = None
            if not models[key] or not row["data"]:
                continue
            fields = publication.fields(*client, key, row["operation"], json.loads(row["data"]), models[key])
            if "id" not in fields:
                continue
        item = {name: row[name] for name in ("delivery_id", "object_key", "event_id", "request_id", "status", "attempt_no")}
        item["operation"] = row["callback"] or row["operation"]
        for date in ("created_at", "updated_at"):
            item[date] = row[date].isoformat() + "Z"
        items.append(item)
    after = records[limit - 1]["cdc_order"] if len(records) > limit else None
    return dict(items=items, next_cursor=next_cursor(db, client, "portal/history", after))


def preview(db, client, catalog, case):
    name = case.get("name")
    args = case.get("arguments", {})
    if not isinstance(name, str) or name not in catalog:
        return dict(allowed=False, conflict=False, code="denied", fields=[])
    try:
        validate(catalog[name], args)
    except Fault as fault:
        return dict(allowed=False, conflict=False, code=fault.code, fields=[])
    key, op = name.split(".")
    if op in ("list", "one"):
        op = "read"
    return simulate(db, *client, key, op, external_id=args.get("external_id"),
                    data=args.get("data"), expected=args.get("expected"), filters=args.get("filters"))


def run_cases(db, client, catalog, payload):
    cases = document(payload, {"cases"}).get("cases")
    require(isinstance(cases, list) and 1 <= len(cases) <= 20, "invalid-cases")
    results = []
    for case in cases:
        expected = document(case, {"name", "arguments", "expect"}).get("expect")
        require(expected in ("allowed", "denied", "conflict"), "invalid-expectation")
        result = preview(db, client, catalog, case)
        actual = "conflict" if result["conflict"] else "allowed" if result["allowed"] else "denied"
        results.append(dict(passed=expected == actual, actual=actual, code=result["code"]))
    return dict(results=results)


def serve(db, client, action, payload):
    if action == "history":
        return history(db, client, payload)
    spec = OpenApi(db).generate(*client)
    if action == "sdk":
        from .sdk import generate
        require(payload in ("php", "python", "js", "java", "csharp"), "invalid-language")
        filename, content = generate(spec, payload)
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", filename):
            raise Fault(503, "invalid-filename")
        return dict(filename=filename, content=content)
    catalog = {tool["name"]: tool for tool in tools(spec, sandbox=True) if tool["name"] != "requestStatus"}
    if action == "operations":
        return list(catalog.values())
    if action == "sandbox":
        return preview(db, client, catalog, document(payload, {"name", "arguments"}))
    if action == "tests":
        return run_cases(db, client, catalog, payload)
    raise Fault(404, "not-found")
