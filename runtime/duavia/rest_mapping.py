import json
import re
from functools import lru_cache
from urllib.parse import unquote, urlsplit

from .access import Access
from .db import Fault
from .inbox import document, valid_id
from . import connectors, profile_ngds, profiles, rest_transform
from .standard_documents import check_mapping
from .shape import require

COLUMNS = "object_key,direction,operation,method,path,fields,format,root"
WHERE = "scope_id=%s AND connection_id=%s AND object_key=%s AND direction=%s AND operation=%s"
SEGMENT = re.compile(r"[A-Za-z0-9._~!$&'()*+,=:@-]+")
EXTERNAL = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")
SAP_PORTS = (44300, 44309)


@lru_cache(maxsize=32)
def _read_fields(raw, fmt, path):
    stored = json.loads(raw)
    compiled = stored.get("compiled")
    if isinstance(compiled, dict):
        fields = stored["paths"]
    else:
        fields = stored["paths"] if fmt == "ngds" else stored
        segments = {}
        compiled = dict(tree=field_tree(fields, segments), segments=segments, route=path.split("{id}", 1))
    result = dict(fields=fields, compiled=compiled)
    if "paths" in stored and isinstance(stored.get("compiled"), dict):
        result.update({k: stored[k] for k in ("connector", "transforms") if k in stored})
    if fmt == "ngds":
        result["schema"] = stored["schema"]
    return result


def _unpack(row):
    return {**row, **_read_fields(row["fields"], row["format"], row["path"])}


def lookup(db, scope, connection, key, direction, operation):
    with db.sql().cursor() as cur:
        cur.execute(f"SELECT {COLUMNS} FROM ixl_rest_mappings WHERE {WHERE}",
                    (scope, connection, key, direction, operation))
        row = cur.fetchone()
    return _unpack(row) if row else None


def has_outbound(db, scope, connection, key):
    with db.sql().cursor() as cur:
        cur.execute("""SELECT 1 FROM ixl_rest_mappings WHERE scope_id=%s AND connection_id=%s
                     AND object_key=%s AND direction='outbound' LIMIT 1""", (scope, connection, key))
        return bool(cur.fetchone())


def validate_path(path, placeholder):
    require(isinstance(path, str) and path.startswith("/") and "//" not in path, "invalid-path")
    parts = path.strip("/").split("/") if path != "/" else []
    require(parts.count("{id}") <= int(placeholder), "invalid-path")
    for segment in parts:
        if segment == "{id}":
            continue
        require(SEGMENT.fullmatch(re.sub(r"%[0-9a-fA-F]{2}", "a", segment)), "invalid-path")
        try:
            text = unquote(segment, errors="strict")
        except UnicodeDecodeError:
            raise Fault(422, "invalid-path") from None
        require(text.isprintable() and text not in (".", "..")
                and not any(c in text for c in "/\\{}?#%"), "invalid-path")


def allowed_port(port, allow_sap):
    return port in (None, 443) or allow_sap and port in SAP_PORTS


@lru_cache(maxsize=128)
def validate_base(url, *, allow_sap=False):
    require(isinstance(url, str) and re.fullmatch(r"https://[!-~]+", url)
            and not any(c in url for c in ("?", "#", "\\")), "invalid-endpoint")
    try:
        parsed = urlsplit(url)
        require(parsed.hostname and parsed.username is None and allowed_port(parsed.port, allow_sap), "invalid-endpoint")
    except ValueError:
        raise Fault(422, "invalid-endpoint") from None
    if parsed.path:
        validate_path(parsed.path, False)
    return url.rstrip("/")


def validate_destination(cur, scope, connection, destination, port, enabled):
    sap = port in SAP_PORTS
    fields = "fields,format,path" if sap else "1"
    limit = "" if sap else " LIMIT 1"
    cur.execute(f"""SELECT {fields} FROM ixl_rest_mappings WHERE scope_id=%s AND connection_id=%s
                    AND direction='outbound'{limit}""", (scope, connection))
    mappings = cur.fetchall()
    if mappings:
        require(enabled, "invalid-endpoint")
        if sap:
            require(all(_unpack(row).get("connector") == "sap" for row in mappings), "invalid-endpoint")
        validate_base(destination, allow_sap=sap)


def field_tree(fields, segments=None):
    result = {}
    for key, path in fields.items():
        require(isinstance(path, str) and len(path) <= 512, "invalid-fields")
        parts = path.split(".")
        require(len(parts) <= 16 and all(EXTERNAL.fullmatch(p) for p in parts), "invalid-fields")
        if segments is not None:
            segments[key] = parts
        node = result
        for part in parts[:-1]:
            node = node.setdefault(part, {})
            require(isinstance(node, dict), "invalid-fields")
        require(parts[-1] not in node, "invalid-fields")
        node[parts[-1]] = key
    return result


def project(mapping, data):
    if mapping["fields"].keys() - data.keys():
        raise Fault(422, "invalid-fields")

    def build(tree):
        return {part: build(node) if isinstance(node, dict) else data[node] for part, node in tree.items()}

    return build(mapping["compiled"]["tree"])


def options(cur, db, actor, body):
    actor.require("Admin")
    document(body, {"connection_id"})
    connection = valid_id(body.get("connection_id"))
    cur.execute("SELECT 1 FROM ixl_connections WHERE scope_id=%s AND connection_id=%s", (actor.scope, connection))
    if not cur.fetchone():
        raise Fault(404, "connection")
    cur.execute(f"""SELECT {COLUMNS} FROM ixl_rest_mappings WHERE scope_id=%s AND connection_id=%s
                    ORDER BY object_key,direction,operation""", (actor.scope, connection))
    items = [_unpack(row) for row in cur.fetchall()]
    for item in items:
        del item["compiled"]
        if item["format"] == "ngds":
            item["profile"] = profile_ngds.describe(item["schema"])
    cur.execute("""SELECT object_key,label,definition FROM ixl_objects
                   WHERE status='active' AND definition IS NOT NULL ORDER BY object_key""")
    objects = [{**row, "definition": json.loads(row["definition"])} for row in cur.fetchall()]
    return dict(items=items, objects=objects, profiles=profiles.catalog(), connectors=connectors.CATALOG)


def validate_profile(db, mapping):
    if "connector" in mapping or "transforms" in mapping:
        rest_transform.validate(mapping)
        if "connector" in mapping:
            require(type(mapping["connector"]) is str and mapping["connector"] in connectors.CATALOG
                    and mapping["operation"] in connectors.CATALOG[mapping["connector"]]["operations"]
                    and connectors.validate(mapping), "invalid-connector")
        return {}
    require(mapping["format"] in profiles.PROFILES, "invalid-format")
    profiles.validate_mapping(mapping)
    check_mapping(mapping, Access(db).definition(mapping["object_key"]))
    return {}
