import hashlib
import json
import ssl
from contextlib import contextmanager
from urllib.parse import urlencode

from urllib3 import HTTPSConnectionPool, Timeout
from urllib3.exceptions import HTTPError

from .access import Access
from .admin_roles import settings
from .db import Fault
from .formats import unique
from .inbox import document, valid_id
from .rest_mapping import validate_base
from .shape import require
from .webhooks import Secrets, resolve

LIMIT = 100
MAX_BYTES = 4 * 1024 * 1024


def contract(cur, db, scope, connection, key):
    acl = Access(db)
    definition, granted = acl.grant(scope, connection, key, "read")
    filters = acl.filters(scope, connection, definition, "read", granted, None)
    fields = {f["key"] for f in definition["fields"] if f.get("internal") is not True} & granted
    require("id" in fields, "fields-denied")
    cur.execute("""SELECT destination FROM ixl_connections WHERE scope_id=%s AND connection_id=%s
                   AND channel='https' AND status='active'""", (scope, connection))
    dest = cur.fetchone()
    require(dest, "invalid-endpoint")
    base = validate_base(dest["destination"])
    masks = acl.masks(scope, connection, key)
    signature = json.dumps([definition, filters, sorted(fields), masks, base], sort_keys=True, separators=(",", ":"))
    return hashlib.md5(signature.encode()).hexdigest(), base, definition, fields, filters


@contextmanager
def connection(target, ip, config):
    connect, timeout = config["connect_seconds"], config["timeout_seconds"]
    with HTTPSConnectionPool(ip, port=443, assert_hostname=target.hostname, server_hostname=target.hostname,
                             cert_reqs=ssl.CERT_REQUIRED, timeout=Timeout(connect=connect, total=timeout)) as pool:
        yield pool


def page(cur, db, run, base, cursor):
    config = settings(cur)
    token = Secrets(db, run["scope_id"], run["connection_id"]).get("outbound")
    if not token:
        raise Fault(403, "outbound-credential")
    query = {"limit": LIMIT}
    if cursor:
        query["cursor"] = cursor
    try:
        target, ip = resolve(base + run["path"])
        headers = {"Host": target.netloc, "Accept": "application/json", "Accept-Encoding": "identity",
                   "Authorization": "Bearer " + db.open(token["material"]), "IXL-Correlation-Id": run["run_id"]}
        with connection(target, ip, config) as pool:
            with pool.urlopen("GET", target.path + "?" + urlencode(query), headers=headers, preload_content=False,
                              retries=False, redirect=False) as response:
                if response.status != 200:
                    raise Fault(502, "http-" + str(response.status))
                media = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
                require(media == "application/json", "partner-response")
                raw = response.read(MAX_BYTES + 1, decode_content=False)
        require(len(raw) <= MAX_BYTES, "partner-size")
        body = document(json.loads(raw.decode("utf8"), object_pairs_hook=unique))
        items = body.get("items")
        require(type(items) is list and len(items) <= LIMIT and "next_cursor" in body, "partner-response")
        after = body["next_cursor"]
        if after is not None:
            require(items and valid_id(after, 8192) != cursor, "partner-cursor")
        return items, after
    except (OSError, HTTPError):
        raise Fault(502, "network") from None
    except (ValueError, RecursionError):
        raise Fault(422, "partner-response") from None
