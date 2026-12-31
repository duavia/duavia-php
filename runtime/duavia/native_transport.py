import base64
import ssl
from contextlib import nullcontext
from io import BytesIO

from botocore.awsrequest import AWSResponse
from botocore.exceptions import HTTPClientError
from urllib3 import HTTPHeaderDict, HTTPResponse, HTTPSConnectionPool, Timeout
from urllib3.exceptions import HTTPError, SSLError

from . import binlog


class ResponseLimit(ValueError):
    def __init__(self, status, after):
        super().__init__("response-limit")
        self.status, self.after = status, after


def enabled():
    return binlog.connector() != "python"


def request(method, url, headers, body, *, address=None, connect, timeout, maximum):
    from .native_worker import exchange

    if address is None:
        from .webhooks import resolve
        _, address = resolve(url)
    headers = {k: v.decode("latin-1") if isinstance(v, bytes) else str(v) for k, v in headers.items()}
    if isinstance(body, str):
        body = body.encode()
    encoded = base64.b64encode(body or b"").decode("ascii")
    reply = exchange(dict(url=url, address=address, method=method, headers=headers,
                          body=encoded, timeout=timeout, connect=connect, maximum=maximum))
    error, status = reply["error"], reply["status"]
    if error == "tls":
        raise SSLError("native-tls")
    if error == "too-large":
        raise ResponseLimit(status, reply["after"])
    if error or type(status) is not int or not 100 <= status <= 599:
        raise OSError("native-http")
    raw = base64.b64decode(reply["body"], validate=True)
    if len(raw) > maximum:
        raise ResponseLimit(status, reply["after"])
    returned = HTTPHeaderDict(reply["headers"])
    if reply["cookies"]:
        returned.discard("Set-Cookie")
        for cookie in reply["cookies"]:
            returned.add("Set-Cookie", cookie)
    response = HTTPResponse(body=BytesIO(raw), status=status, headers=returned, preload_content=False,
                            request_method=method, request_url=url)
    response.native_after = reply["after"]
    return response


def connection(target, ip, connect, timeout, maximum):
    if enabled():
        return nullcontext(NativePool(target, ip, connect, timeout, maximum))
    return HTTPSConnectionPool(ip, port=target.port or 443, assert_hostname=target.hostname,
                               server_hostname=target.hostname, cert_reqs=ssl.CERT_REQUIRED,
                               timeout=Timeout(connect=connect, total=timeout))


class NativePool:
    def __init__(self, target, ip, connect, timeout, maximum):
        self.base = "https://" + target.netloc
        self.ip, self.connect, self.timeout, self.maximum = ip, connect, timeout, maximum

    def urlopen(self, method, path, *, headers, body=None, preload_content, retries, redirect):
        if preload_content or retries or redirect or not path.startswith("/"):
            raise ValueError("native-request")
        maximum = 0 if headers.get("X-CSRF-Token") == "Fetch" else self.maximum
        return request(method, self.base + path, headers, body, address=self.ip, connect=self.connect,
                       timeout=self.timeout, maximum=maximum)


def aws_send(**kwargs):
    prepared = kwargs["request"]
    try:
        response = request(prepared.method, prepared.url, prepared.headers, prepared.body,
                           connect=4, timeout=10, maximum=4 * 1024 * 1024)
        return AWSResponse(prepared.url, response.status, response.headers, response)
    except (OSError, HTTPError, ValueError):
        raise HTTPClientError(error="native-aws") from None
