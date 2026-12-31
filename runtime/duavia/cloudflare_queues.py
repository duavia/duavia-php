import base64
import json
import re
import ssl

from pymysql import MySQLError
from urllib3 import HTTPSConnectionPool, Timeout
from urllib3.exceptions import HTTPError

from . import native_transport
from .db import Fault
from .formats import unique
from .rest_delivery import public_event
from .shape import require
from .webhooks import Secrets, delay

API = "https://api.cloudflare.com"
ROOT = "/client/v4/accounts/"
IDENTIFIER = re.compile("[0-9a-fA-F]{32}")
QUEUE = re.compile(ROOT + "[0-9a-f]{32}/queues/[0-9a-f]{32}")
HTTP = HTTPSConnectionPool("api.cloudflare.com", cert_reqs=ssl.CERT_REQUIRED, maxsize=32,
                           timeout=Timeout(connect=4, read=10), retries=False)


class ServiceError(Fault):
    def __init__(self, status=None, after=0):
        self.http_status, self.after = status, after
        temporary = status is None or status >= 500 or status in (408, 425, 429)
        code = "cloudflare-token" if status in (401, 403) else "cloudflare-queue" if status == 404 else "cloudflare-service"
        super().__init__(503 if temporary else 422, code)


def request(queue, token, suffix="", payload=None):
    require(isinstance(queue, str) and queue.startswith(API) and QUEUE.fullmatch(queue[len(API):]), "cloudflare-queue")
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    body = None if payload is None else json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    try:
        method = "GET" if body is None else "POST"
        if native_transport.enabled():
            response = native_transport.request(method, queue + suffix, headers, body,
                                                connect=4, timeout=14, maximum=4 * 1024 * 1024)
        else:
            response = HTTP.request(method, queue[len(API):] + suffix, headers=headers,
                                    body=body, redirect=False, retries=False)
        if not 200 <= response.status < 300:
            raise ServiceError(response.status, delay(response))
        data = json.loads(response.data)
    except (HTTPError, OSError, ValueError):
        raise ServiceError() from None
    if not isinstance(data, dict) or data.get("success") is not True:
        raise ServiceError()
    result = data.get("result")
    if result is not None and not isinstance(result, dict):
        raise ServiceError()
    return result or {}


def configure(cur, db, scope, connection, body):
    from .admin_aws import retained
    options = body.get("cloudflare")
    require(isinstance(options, dict) and options.keys() <= {"account", "token", "input", "output"}, "cloudflare-config")
    account = options.get("account")
    require(isinstance(account, str) and IDENTIFIER.fullmatch(account), "cloudflare-config")

    def url(key):
        identifier = options.get(key)
        if identifier in (None, ""):
            return None
        require(isinstance(identifier, str) and IDENTIFIER.fullmatch(identifier), "cloudflare-config")
        return API + ROOT + account.lower() + "/queues/" + identifier.lower()

    incoming, output = url("input"), url("output")
    require((incoming or output) and (output or not body.get("destination")), "cloudflare-config")
    require(incoming != output, "duplicate-queue")
    token = options.get("token")
    if token in (None, ""):
        token = retained(cur, db, scope, connection, "cloudflare")["token"]
    require(isinstance(token, str) and re.fullmatch("[!-~]{1,2048}", token), "cloudflare-token")
    for queue in (incoming, output):
        if not queue:
            continue
        result = request(queue, token)
        require(result.get("queue_id") == queue.rsplit("/", 1)[1], "cloudflare-queue")
        if queue == incoming or body.get("destination"):
            require(any(c.get("type") == "http_pull" for c in result.get("consumers", [])), "cloudflare-http-pull")
    return (None, output, incoming, None, None), {"token": token}


def credential(db, route):
    item = Secrets(db, route["scope_id"], route["connection_id"]).get("cloudflare")
    if not item:
        raise Fault(403, "cloudflare-token-required")
    return json.loads(db.open(item["material"]))["token"]


def publish(db, route, raw):
    event = public_event(json.loads(raw))
    if len(json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode()) > 128000:
        return "failed", None, "message-too-large", 0
    try:
        request(route["queue_url"], credential(db, route), "/messages", {"body": event, "content_type": "json"})
    except ServiceError as error:
        state = "retry" if error.status == 503 else "blocked" if error.code == "cloudflare-token" else "failed"
        return state, error.http_status, error.code, error.after
    return "queued" if route["destination"] else "published", 200, None, 0


def decode(message):
    value = message["body"]
    kind = message.get("metadata", {}).get("CF-Content-Type", "json")
    require(kind in ("json", "text", "bytes") and isinstance(value, str), "invalid-document")
    if kind != "text":
        value = base64.b64decode(value, validate=True).decode("utf-8")
    event = json.loads(value, object_pairs_hook=unique)
    require(isinstance(event, dict), "invalid-document")
    return event


def consume(db, route, kind, settings, process):
    queue, token = route[kind], credential(db, route)
    batch = {"batch_size": 10 if kind == "inbound_queue_url" else 1,
             "visibility_timeout_ms": min(settings["lease_seconds"], 43200) * 1000}
    result = request(queue, token, "/messages/pull", batch)
    messages = result.get("messages", [])
    if not messages:
        return 4
    acks, retries = [], []
    for message in messages:
        lease = {"lease_id": message["lease_id"]}
        try:
            done = db.running() and process(decode(message))
        except (Fault, MySQLError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            done = False
        if done:
            acks.append(lease)
            continue
        attempts = max(0, message.get("attempts", 1) - 1)
        initial, cap = settings.get("retry_seconds", 5), settings.get("retry_cap_seconds", 900)
        if native_transport.enabled():
            from .native_worker import exchange
            delay = exchange(dict(action="queueRetry", failures=attempts, retry_seconds=initial,
                                  retry_cap_seconds=cap))["delay"]
        else:
            delay = min(86400, cap, initial * 2**min(30, attempts))
        retries.append(dict(lease, delay_seconds=delay))
    saved = request(queue, token, "/messages/ack", {"acks": acks, "retries": retries})
    if (saved.get("ackCount", len(acks)) != len(acks) or saved.get("retryCount", len(retries)) != len(retries)
            or saved.get("warnings") or retries):
        raise Fault(503, "cloudflare-queue")
    return 0
