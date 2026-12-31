import hashlib
import json
from urllib.parse import quote

from .formats import encode, validate_format
from .profiles import ixl_event
from .rest_mapping import has_outbound, lookup, project, validate_base, validate_path
from .shape import require


def route(db, target, scope, connection, key, operation):
    from .aws_channels import route_key
    endpoint = route_key(target)
    if target["channel"] == "aws" and target["topic_arn"] and not target["queue_url"]:
        return endpoint, None
    mapping = lookup(db, scope, connection, key, "outbound", operation)
    if mapping is None:
        if has_outbound(db, scope, connection, key):
            return None, None
        return endpoint, None
    snapshot = {"route": endpoint, "mapping": mapping}
    encoded = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return "rest:" + hashlib.md5(encoded).hexdigest(), snapshot


def public_event(body):
    return {key: value for key, value in body.items() if key != "_rest"}


def stored_route(snapshot):
    if snapshot is None or "schema" not in snapshot["mapping"]:
        return snapshot
    return {**snapshot, "mapping": {k: v for k, v in snapshot["mapping"].items() if k != "schema"}}


def aws_body(raw):
    body = json.loads(raw)
    return json.dumps(public_event(body), ensure_ascii=False) if "_rest" in body else raw


def request(base, snapshot, event):
    data = event["data"]
    mapping = snapshot["mapping"]
    method, path = mapping["method"], mapping["path"]
    require(method in ("POST", "PUT", "PATCH", "DELETE"), "invalid-method")
    validate_path(path, True)
    validate_format(mapping)
    parts = path.split("/")
    if "{id}" in parts:
        alias = data.get("id")
        require(isinstance(alias, str) and alias and alias not in (".", ".."), "invalid-external-id")
        parts[parts.index("{id}")] = quote(alias, safe="")
    url = validate_base(base) + "/".join(parts)
    if method == "DELETE":
        require(mapping["operation"] == "delete" and "{id}" in path and not mapping["fields"], "invalid-delete")
        return method, url, b"", None
    projected = project(mapping["fields"], data)
    if mapping["format"] == "ixl":
        projected = ixl_event(mapping, event, projected)
    raw, content_type = encode(mapping, projected)
    return method, url, raw, content_type
