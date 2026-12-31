import base64

from .db import Fault
from .formats import decode
from .inbox import Inbox, document, valid_id
from .profiles import PROFILES, receive_ixl
from .rest_mapping import lookup
from .rest_transform import apply


def extract(tree, payload):
    fields = {}
    for part, value in document(payload, tree.keys()).items():
        target = tree[part]
        if isinstance(target, dict):
            fields.update(extract(target, value))
        else:
            fields[target] = value
    return fields


def receive_mapped(db, client, key, operation, idem, expected, encoded, media):
    inbox = Inbox(db)
    definition, _ = inbox.acl.grant(*client, key, operation)
    mapping = lookup(db, *client, key, "inbound", operation)
    if not mapping:
        raise Fault(404, "not-found")
    payload = decode(mapping, base64.b64decode(encoded, validate=True), media, definition)
    if mapping["format"] == "ixl":
        return receive_ixl(inbox, client, mapping, payload, idem, expected)
    changes = payload if mapping["format"] in PROFILES else extract(mapping["compiled"]["tree"], payload)
    changes = apply(mapping, changes, definition)
    remote = None
    if operation != "create" or "id" in changes:
        remote = valid_id(changes.pop("id", None), 160)
    return inbox.receive(*client, idem, key, operation, remote, changes, expected or {})
