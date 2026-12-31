import json
from datetime import datetime

from . import masking
from .access import Access, owner_restricted
from .admin_integrations import valid_rule
from .db import Fault
from .identities import as_str, parse_field
from .mysql_reads import Reads
from .shape import names, require
from .source_db import source_connection
from .source_reads import SourceReads


class Policy(Access):
    def __init__(self, db, shape, grants):
        super().__init__(db)
        self.shape = shape
        self.rules = None
        if grants is not None:
            require(type(grants) is list and 1 <= len(grants) <= 2, "permission")
            self.rules = {}
            for grant in grants:
                require(type(grant) is dict, "permission")
                direction, op = grant.get("direction"), grant.get("operation")
                outbound = direction == "outbound"
                require(op in ("create", "update", "delete") if outbound
                        else direction == "inbound" and op in shape.operations, "operation")
                fields = names(grant.get("fields"))
                allowed = shape.operations.get("read" if outbound else op, {}).get("fields", [])
                require(set(fields) <= set(allowed) and (direction, op) not in self.rules, "fields")
                rule = grant.get("record_filter")
                if rule is not None:
                    valid_rule(rule, shape.fields)
                if op == "read":
                    require(owner_restricted(shape.fields.values(), rule), "partner-owner")
                masks = masking.validate(grant.get("masks", {}), fields if op == "read" else [])
                self.rules[direction, op] = dict(fields=json.dumps(fields), masks=json.dumps(masks),
                                                 record_filter=json.dumps(rule) if rule else None)

    def definition(self, key):
        require(key == self.shape.key, "object-key")
        return self.shape.definition

    def _rule(self, scope, connection, key, direction, op):
        if self.rules is None:
            return super()._rule(scope, connection, key, direction, op)
        return self.rules.get((direction, op))


def record(db, keys, shape, external, relevant):
    local = keys.local(shape.key, external)
    if "source" in db.config:
        with source_connection(db) as source:
            data = SourceReads(source, shape, keys).one(local)
    else:
        data = Reads(shape, keys).one(local)
    data["id"] = external
    for key, field in shape.fields.items():
        if key in relevant and key != "id" and field.get("mapping") and data.get(key) is not None:
            mapped = keys.find(field["mapping"], "local_key", data[key])
            if not mapped or mapped["status"] != "active":
                raise Fault(409, "identity-unresolved")
            data[key] = as_str(mapped["external_id"])
    return data


def values(shape, body, key, keys=None):
    data = body.get(key, {})
    require(type(data) is dict and data.keys() <= shape.fields.keys(), "invalid-fields")
    result = {}
    for name, value in data.items():
        field = shape.fields[name]
        if body.get("form") and field["type"] == "integer" and isinstance(value, str):
            require(value.removeprefix("-").isascii() and value.removeprefix("-").isdigit()
                    and len(value) <= 21, "invalid-" + name)
            value = int(value)
        parsed = parse_field(field, value)
        if isinstance(parsed, datetime):
            value = parsed.isoformat(timespec="microseconds") + "Z"
        if parsed is not None and keys and field.get("mapping") and name != "id":
            keys.local(field["mapping"], value)
        result[name] = value
    return result
