import json
import socket
from ipaddress import ip_address, ip_network
from urllib.parse import urlsplit

from urllib3 import HTTPSConnectionPool, Timeout
from urllib3.exceptions import HTTPError

from .db import Fault
from .shape import require


NETWORKS = tuple(ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
                                         "127.0.0.0/8", "::1/128", "fc00::/7"))


def endpoint(value):
    require(isinstance(value, str) and value.isascii() and len(value) <= 2048 and "\\" not in value
            and all(32 < ord(c) < 127 for c in value), "invalid-endpoint")
    try:
        url = urlsplit(value)
        require(url.scheme == "https" and url.hostname and url.username is None and not url.fragment
                and not url.query and url.port != 0 and not url.hostname.endswith(".")
                and not url.path.startswith("//"), "invalid-endpoint")
        addresses = socket.getaddrinfo(url.hostname, url.port or 443, type=socket.SOCK_STREAM)
        ips = [ip_address(item[4][0]) for item in addresses]
    except (OSError, ValueError) as err:
        raise Fault(503, "business-host") from err
    require(ips and all(any(ip in net for net in NETWORKS) for ip in ips), "business-network")
    return url, str(ips[0])


def connection(url, address, maximum):
    return HTTPSConnectionPool(address, port=url.port or 443, server_hostname=url.hostname,
                               assert_hostname=url.hostname, cert_reqs="CERT_REQUIRED",
                               timeout=Timeout(connect=5, total=30))


def send(db, route, payload):
    url, address = endpoint(route["target"])
    headers = {"Host": url.netloc, "Authorization": "Bearer " + db.open(route["token"]),
               "Content-Type": "application/json", "Idempotency-Key": payload["request_id"],
               "IXL-Correlation-Id": payload["correlation_id"]}
    try:
        maximum = 4096 if payload["operation"] == "create" else 0
        with connection(url, address, maximum) as pool:
            with pool.urlopen("POST", url.path or "/", headers=headers, body=json.dumps(payload).encode(),
                              retries=False, redirect=False, preload_content=False) as response:
                status = response.status
                if status not in (200, 201, 204):
                    retry = status in (408, 429) or status >= 500
                    raise Fault(503 if retry else 409 if status in (409, 412) else 422, "business-http-" + str(status))
                if payload["operation"] == "create":
                    raw = response.read(4097, decode_content=False)
                    require(len(raw) <= 4096, "business-response")
                    result = json.loads(raw)
                    require(isinstance(result, dict), "business-response")
                    return result.get("local_id")
    except (HTTPError, OSError) as exc:
        raise Fault(503, "business-request-failed") from exc
    except (ValueError, RecursionError) as exc:
        raise Fault(422, "business-response") from exc
