import asyncio
import base64
import hmac
import json
import ssl
from pathlib import Path
from urllib.parse import urlsplit
from queue_store import current, enqueue, root

trigger = Path("private/verify-key").read_text().strip()
admin = "dev.duavia.eu"
api = "dev-api.duavia.eu"
route = root / "routing"
woo = "/wp-json/wc/v3/customers"


async def report(ws, req, data):
    status = 200
    try:
        if req["path"] == "/admin/verification.json" and req["method"] == "GET":
            document = await asyncio.to_thread(current)
        elif (req["path"] == "/admin/verify-push" and req["method"] == "POST"
              and hmac.compare_digest(req["headers"].get("authorization", ""), "Bearer " + trigger)):
            document = await asyncio.to_thread(enqueue, json.loads(data))
        else:
            status, document = 404, {}
    except (ValueError, TypeError, AttributeError):
        status, document = 400, {}
    headers = [("Content-Type", "application/json"), ("Cache-Control", "no-store")]
    await ws.send_json(dict(id=req["id"], status=status, headers=headers))
    await ws.send_json(dict(id=req["id"], data=base64.b64encode(json.dumps(document).encode()).decode()))
    await ws.send_json(dict(id=req["id"], end=True))


def destination(req, headers, tls):
    host, path = req["host"], req["path"]
    clean = urlsplit(path).path
    auth = headers.get("authorization", "")
    ticket = headers.pop("x-duavia-verify", "")
    if host == api and (clean == woo or clean.startswith(woo + "/")):
        segment = clean[len(woo):]
        if not auth or (segment and not segment[1:].isdigit()) or req["method"] not in ("GET","POST","PUT","DELETE"):
            raise ValueError()
        headers["X-Forwarded-Proto"] = "https"
        return "http://127.0.0.1:3808", True
    if host == api and clean in ("/api/verification", "/api/verification/items", "/api/verification/mapped"):
        if not auth:
            raise ValueError()
        return "http://127.0.0.1:3832", True
    if route.exists():
        keys = json.loads(route.read_text())
        if hmac.compare_digest(ticket, keys["ticket"]) or (keys.get("bearer") and
                hmac.compare_digest(auth, "Bearer " + keys["bearer"])):
            return "https://127.0.0.3:8080", ssl.create_default_context(cafile=root / "state/server.crt")
    return "https://127.0.0.2:8080", tls
