import hashlib
import json
from urllib.parse import quote

from . import connectors, rest_transform, network
from .db import Fault
from .formats import encode
from .profiles import ixl_event
from .rest_mapping import has_outbound, lookup, project, validate_base
from .shape import require


def route(db, target, scope, connection, key, operation):
    from .aws_channels import route_key
    if target["channel"] == "network":
        enabled = target["destination"] == network.MARKER and operation in network.EVENTS
        return (network.MARKER if enabled else None), None
    if target["destination"] == network.MARKER:
        return None, None
    if target["channel"] == "cloudflare":
        config = json.dumps([target["queue_url"], target["destination"]], separators=(",", ":"))
        endpoint = "cloudflare:" + hashlib.md5(config.encode()).hexdigest()
        if not target["destination"]:
            return endpoint, None
    else:
        endpoint = route_key(target)
    if target["channel"] == "aws" and target["topic_arn"] and not target["queue_url"]:
        return endpoint, None
    mapping = lookup(db, scope, connection, key, "outbound", operation)
    if mapping is None:
        if has_outbound(db, scope, connection, key):
            return None, None
        return endpoint, None
    snapshot = {"route": endpoint, "mapping": mapping}
    encoded = json.dumps(stored_route(snapshot, True), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return "rest:" + hashlib.md5(encoded).hexdigest(), snapshot


def public_event(body):
    return {key: value for key, value in body.items() if key != "_rest"}


def stored_route(snapshot, include_schema=False):
    if snapshot is None:
        return None
    hidden = {"compiled"} if include_schema else {"compiled", "schema"}
    return {**snapshot, "mapping": {k: v for k, v in snapshot["mapping"].items() if k not in hidden}}


def aws_body(raw):
    body = json.loads(raw)
    return json.dumps(public_event(body), ensure_ascii=False) if "_rest" in body else raw


def request(base, snapshot, event, remote=None):
    data = event["data"]
    mapping = snapshot["mapping"]
    method = mapping["method"]
    require(method in ("POST", "PUT", "PATCH", "DELETE"), "invalid-method")
    parts = mapping["compiled"]["route"]
    base = validate_base(base, allow_sap=mapping.get("connector") == "sap")
    url = base + parts[0]
    if len(parts) == 2:
        alias = data.get("id")
        require(isinstance(alias, str) and alias and alias not in (".", ".."), "invalid-external-id")
        url += quote(alias, safe="") + parts[1]
    if method == "DELETE":
        require(mapping["operation"] == "delete" and len(parts) == 2 and not mapping["fields"], "invalid-delete")
        return method, url, b"", None
    projected = project(mapping, rest_transform.apply(mapping, data))
    if "connector" in mapping:
        try:
            method, path, projected = connectors.prepare(mapping["connector"], mapping["operation"], projected, remote)
        except ValueError:
            raise Fault(422, "connector-id") from None
        url = base + path
    if mapping["format"] == "ixl":
        projected = ixl_event(mapping, event, projected)
    raw, content_type = encode(mapping, projected)
    return method, url, raw, content_type
