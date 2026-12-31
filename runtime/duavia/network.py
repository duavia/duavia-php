import json
import socket
import time
from itertools import groupby

from .access import owner_restricted
from .db import Fault, HOME
from .shape import require
from .worker_signals import DISPATCH


MARKER = "duavia://network"
EVENTS = ("create", "update", "delete")


def unrestricted(cur, pair, lock):
    cur.execute("SELECT 1 FROM ixl_connection_networks WHERE scope_id=%s AND connection_id=%s LIMIT 1 " + lock, pair)
    return not cur.fetchone()


def configure(cur, scope, connection, body):
    channel = body["channel"]
    pair = scope, connection
    if body.get("connection_id"):
        cur.execute("SELECT channel FROM ixl_connections WHERE scope_id=%s AND connection_id=%s FOR UPDATE", pair)
        row = cur.fetchone()
        if not row:
            raise Fault(404, "connection")
        if row["channel"] != channel:
            for query in (
                "SELECT 1 FROM ixl_deliveries WHERE scope_id=%s AND destination_id=%s AND status NOT IN ('accepted','published','abandoned')",
                "SELECT 1 FROM ixl_inbox WHERE scope_id=%s AND connection_id=%s AND status IN ('pending','processing')",
                "SELECT 1 FROM ixl_outbox WHERE scope_id=%s AND destination_id=%s AND planned_at IS NULL",
            ):
                cur.execute(query + " LIMIT 1 FOR UPDATE", pair)
                if cur.fetchone():
                    raise Fault(409, "pending-deliveries")
    if channel != "network":
        return body.get("destination") or None
    require(not body.get("allowed_ips") and (not body.get("connection_id") or unrestricted(cur, pair, "FOR UPDATE")),
            "invalid-allowed-ips")
    require(body.get("destination") in (None, "", MARKER) and all(body.get(field) in (None, "") for field in
            ("callback", "aws", "cloudflare", "topic_arn", "queue_url", "inbound_queue_url", "sns_dlq", "sqs_dlq")),
            "invalid-endpoint")
    return MARKER


def active(cur, scope, connection):
    pair = scope, connection
    cur.execute("""SELECT c.connection_key FROM ixl_connections c JOIN ixl_scopes s USING(scope_id)
                WHERE c.scope_id=%s AND c.connection_id=%s AND c.status='active' AND s.status='active'
                AND c.channel='network' AND c.destination=%s AND c.callback IS NULL FOR SHARE""", (*pair, MARKER))
    route = cur.fetchone()
    if not route or not unrestricted(cur, pair, "FOR SHARE"):
        raise Fault(403, "denied")
    return route["connection_key"]


def describe(grants):
    definition = json.loads(grants[0]["definition"])
    if definition["key"] != grants[0]["object_key"]:
        return
    public = {field["key"]: field["type"] for field in definition["fields"] if not field.get("internal")}
    inbound, outbound = {}, {}
    for grant in grants:
        op = grant["operation"]
        allowed = set(json.loads(grant["fields"])) & public.keys()
        if grant["direction"] == "inbound" and op in definition["operations"]:
            names = [name for name in definition["operations"][op].get("fields", []) if name in allowed]
            if op == "read":
                rule = json.loads(grant["record_filter"]) if grant["record_filter"] else None
                if not names or not owner_restricted(definition["fields"], rule):
                    continue
            elif not definition.get("writesConfirmed"):
                continue
            inbound[op] = names
        elif grant["direction"] == "outbound" and op in EVENTS:
            outbound[op] = allowed
    read = inbound.get("read", [])
    outbound = {op: [name for name in read if name in names] for op, names in outbound.items()
                if "id" in read and "id" in names}
    if not inbound and not outbound:
        return
    visible = set().union(*inbound.values(), *outbound.values())
    fields = [dict(key=name, type=kind) for name, kind in public.items() if name in visible]
    return dict(key=definition["key"], fields=fields, inbound=inbound, outbound=outbound)


def job(db, command, args):
    from .inbox import Inbox, valid_id
    require(len(args) == (4 if command == "networkEvent" else 2), "invalid-request")
    pair = valid_id(args[0]), valid_id(args[1])
    if command == "networkEvent":
        with db.sql().cursor() as cur:
            active(cur, *pair)
        return Inbox(db).receive_event(*args, network=True)
    with db.tx() as conn, conn.cursor() as cur:
        name = active(cur, *pair)
        if command == "networkWake":
            cur.execute("""UPDATE ixl_deliveries SET next_attempt_at=UTC_TIMESTAMP(6)
                        WHERE scope_id=%s AND destination_id=%s AND status='retry' AND error_code='network-offline'""", pair)
            DISPATCH.after_commit(conn, pair)
            return {}
        cur.execute("""SELECT p.object_key,p.direction,p.operation,p.fields,p.record_filter,o.definition
                    FROM ixl_permissions p JOIN ixl_objects o USING(object_key)
                    WHERE p.scope_id=%s AND p.connection_id=%s AND o.status='active' AND o.definition IS NOT NULL
                    AND p.operation IN ('read','create','update','delete') ORDER BY p.object_key,p.direction,p.operation""", pair)
        groups = groupby(cur.fetchall(), key=lambda row: row["object_key"])
        return dict(name=name, objects=[item for _, rows in groups if (item := describe(list(rows)))])


def exchange(args):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        end = time.monotonic() + 35
        peer.settimeout(35)
        peer.connect(str(HOME / "network.sock"))
        peer.settimeout(max(0, end - time.monotonic()))
        peer.sendall(json.dumps(["deliver", args], ensure_ascii=False, allow_nan=False).encode() + b"\n")
        data = bytearray()
        while len(data) < 65536:
            peer.settimeout(max(0, end - time.monotonic()))
            chunk = peer.recv(min(4096, 65536 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
            if b"\n" in chunk:
                reply = json.loads(data.partition(b"\n")[0])
                if isinstance(reply, list) and len(reply) == 2:
                    return reply
                break
    return None, None


def deliver(row, transport):
    denied = "blocked", None, "network-denied", 0
    event = json.loads(row["body"])
    if (transport != "network" or row["request_id"] or not row["event_id"] or row["event_id"] != event.get("event_id")
            or event.get("delivery_id") != row["delivery_id"] or event.get("operation") not in EVENTS
            or "_rest" in event or "batch_id" in event):
        return denied
    try:
        code, result = exchange([row["scope_id"], row["destination_id"], row["delivery_id"], event])
        if code == 202 and isinstance(result, dict) and all(isinstance(result.get(k), str) and result[k]
                                                          for k in ("request_id", "status")):
            return "accepted", None, None, 0
        if code in (403, 422):
            return denied
    except (OSError, ValueError, RecursionError):
        pass
    return "retry", None, "network-offline", 0
