from typing import Annotated

from fastapi import APIRouter, Header, Request
from starlette.concurrency import run_in_threadpool

from .api import Client, Database, Idem, accepted, expected_header
from .db import Fault
from .formats import decode
from .inbox import Inbox, document, valid_id
from .profiles import PROFILES, receive_ixl
from .rest_mapping import field_tree, lookup
from .shape import require

router = APIRouter(prefix="/api/mapped")


def _extract(tree, payload):
    fields = {}
    for part, value in document(payload, tree.keys()).items():
        target = tree[part]
        if isinstance(target, dict):
            fields.update(_extract(target, value))
        else:
            fields[target] = value
    return fields


def _receive(db, client, key, operation, idem, expected, raw, media):
    if operation not in ("create", "update", "delete"):
        raise Fault(404, "not-found")
    inbox = Inbox(db)
    definition, _ = inbox.acl.grant(*client, key, operation)
    mapping = lookup(db, *client, key, "inbound", operation)
    if not mapping:
        raise Fault(404, "not-found")
    payload = decode(mapping, raw, media, definition)
    if mapping["format"] == "ixl":
        return receive_ixl(inbox, client, mapping, payload, idem, expected)
    changes = payload if mapping["format"] in PROFILES else _extract(field_tree(mapping["fields"]), payload)
    remote = None
    if operation != "create" or "id" in changes:
        remote = valid_id(changes.pop("id", None), 160)
    return inbox.receive(*client, idem, key, operation, remote, changes, expected_header(expected))


@router.post("/{key}/{operation}")
async def mapped(key: str, operation: str, request: Request, client: Client, db: Database, idem: Idem,
                 ixl_expected: Annotated[str | None, Header()] = None):
    headers = request.headers
    require(len(headers.getlist("idempotency-key")) == 1 and len(headers.getlist("ixl-expected")) <= 1
            and len(headers.getlist("content-type")) == 1, "invalid-document")
    raw = await request.body()
    result = await run_in_threadpool(_receive, db, client, key, operation, idem, ixl_expected, raw, headers["content-type"])
    return accepted(result)
