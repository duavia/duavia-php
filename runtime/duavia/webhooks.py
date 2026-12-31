import base64
import ipaddress
import json
import re
import socket
import ssl
import uuid
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from types import SimpleNamespace
from urllib.parse import urlsplit

from http_message_signatures import HTTPMessageSigner, HTTPMessageVerifier, HTTPMessageSignaturesException, algorithms
from pymysql.err import IntegrityError
from urllib3 import HTTPSConnectionPool, Timeout
from urllib3.exceptions import HTTPError, SSLError

from .db import Fault
from .rest_delivery import request as mapped_request

COVER = ("@method", "@target-uri", "content-digest", "idempotency-key")


class Secrets:
    def __init__(self, db, scope, connection):
        self.db = db
        self.pair = (scope, connection)

    def get(self, kind, key_id=None):
        with self.db.sql().cursor() as cur:
            cur.execute("""SELECT credential_id,material FROM ixl_credentials
                WHERE scope_id=%s AND connection_id=%s AND kind=%s AND status='active' AND revoked_at IS NULL
                AND valid_from<=UTC_TIMESTAMP(6) AND (expires_at IS NULL OR expires_at>UTC_TIMESTAMP(6))
                AND (%s IS NULL OR credential_id=%s) ORDER BY valid_from DESC,credential_id LIMIT 1""",
                (*self.pair, kind, key_id, key_id))
            return cur.fetchone()

    def resolve_private_key(self, key_id):
        row = self.get("signature", key_id)
        if not row:
            raise Fault(403, "unknown-signer")
        return base64.b64decode(self.db.open(row["material"]), validate=True)

    resolve_public_key = resolve_private_key


def verify(db, request, body, scope, connection):
    for header in ("signature", "signature-input", "content-digest", "idempotency-key", "host"):
        if len(request.headers.getlist(header)) != 1:
            raise Fault(401, "signed-header")
    verifier = HTTPMessageVerifier(signature_algorithm=algorithms.HMAC_SHA256,
                                   key_resolver=Secrets(db, scope, connection))
    try:
        signed, = verifier.verify(request, max_age=timedelta(minutes=5), require_components=COVER, body=body)
    except (HTTPMessageSignaturesException, ValueError, TypeError):
        raise Fault(401, "signature") from None
    params = signed.parameters
    if not signed.nonce or not re.fullmatch(r"[A-Za-z0-9._~+/=-]{1,160}", signed.nonce):
        raise Fault(401, "nonce")
    if not params.get("alg") or not params.get("expires") or not 0 < params["expires"] - params["created"] <= 300:
        raise Fault(401, "signature-expired")
    expiry = datetime.fromtimestamp(params["expires"] + 30, timezone.utc).replace(tzinfo=None)
    with db.sql().cursor() as cur:
        try:
            cur.execute("""INSERT INTO ixl_webhook_nonces(scope_id,connection_id,signer_id,nonce,expires_at)
                VALUES(%s,%s,%s,%s,%s)""", (scope, connection, params["keyid"], signed.nonce, expiry))
        except IntegrityError:
            raise Fault(401, "reused-nonce") from None


def resolve(url):
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.port not in (443, None) or parsed.username is not None
                or parsed.fragment or not parsed.hostname or parsed.hostname.endswith(".") or "\\" in url
                or not url.isascii() or any(ord(c) < 33 or ord(c) == 127 for c in url)):
            raise Fault(422, "invalid-endpoint")
        addresses = [ipaddress.ip_address(a[4][0]) for a in socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)]
    except ValueError:
        raise Fault(422, "invalid-endpoint") from None
    for ip in addresses:
        if (not ip.is_global or ip.is_multicast or ip.is_reserved or str(ip) == "168.63.129.16"
                or ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip not in ipaddress.ip_network("2000::/3"))):
            raise Fault(422, "private-network")
    return parsed, str(addresses[0])


def retry_delay(value):
    if not value:
        return 0
    if re.fullmatch(r"[0-9]{1,10}", value):
        return int(value)
    try:
        return max(0, int((parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()) + 1)
    except (ValueError, TypeError, OverflowError):
        return 0


def send(db, job, settings, mapping=None):
    url = job["routed_to"]
    keys = Secrets(db, job["scope_id"], job["destination_id"])
    token = keys.get("outbound")
    if mapping is not None:
        if not token:
            return "blocked", None, "outbound-credential", 0
        method, url, raw, content_type = mapped_request(url, mapping, json.loads(job["body"])["data"])
    else:
        secret = keys.get("signature")
        if not secret:
            return "blocked", None, "signature-credential", 0
        method, raw, content_type = "POST", job["body"].encode("utf-8"), "application/json"
    try:
        target, ip = resolve(url)
        path = (target.path or "/") + ("?" + target.query if target.query else "")
        headers = {"Host": target.netloc, "Idempotency-Key": job["event_id"] or job["request_id"],
                   "IXL-Correlation-Id": job["correlation"]}
        if content_type:
            headers["Content-Type"] = content_type
        if token:
            headers["Authorization"] = "Bearer " + db.open(token["material"])
        if mapping is None:
            req = SimpleNamespace(headers=headers, method=method, url=f"https://{target.netloc}{path}")
            signer = HTTPMessageSigner(signature_algorithm=algorithms.HMAC_SHA256, key_resolver=keys)
            signer.sign(req, key_id=secret["credential_id"], expires=datetime.now(timezone.utc) + timedelta(seconds=120),
                        nonce=str(uuid.uuid4()), covered_component_ids=COVER, body=raw)
        timeout = Timeout(connect=settings.get("connect_seconds", 5), total=settings.get("timeout_seconds", 30))
        with HTTPSConnectionPool(ip, port=443, assert_hostname=target.hostname, server_hostname=target.hostname,
                                 cert_reqs=ssl.CERT_REQUIRED, timeout=timeout) as pool:
            with pool.urlopen(method, path, headers=headers, body=raw, preload_content=False,
                              retries=False, redirect=False) as response:
                status = response.status
                if 200 <= status < 300:
                    return "accepted", status, None, 0
                temporary = status in (408, 429) or status >= 500
                delay = retry_delay(response.headers.get("Retry-After"))
                return "retry" if temporary else "failed", status, f"http-{status}", delay
    except (SSLError, HTTPMessageSignaturesException, ValueError):
        return "failed", None, "tls-or-signature", 0
    except (OSError, HTTPError):
        return "retry", None, "network", 0
