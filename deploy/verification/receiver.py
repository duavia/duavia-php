import base64
import hmac
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import urlsplit

from http_message_signatures import HTTPMessageVerifier, algorithms
from duavia.webhooks import COVER
from suite import ctx, api

lock = threading.Lock()
records = {}
events = {}
mapped = []


def snapshot(path='/', data=None):
    with lock:
        if path == '/items' and data is not None:
            records.clear()
            records.update({item['id']:item for item in data})
        return dict(records=records.copy(), events=list(events.values()), mapped=mapped.copy())


class Signature:
    def resolve_public_key(self, key_id):
        signature = ctx['signature']
        if key_id != signature['credential_id']:
            raise ValueError()
        return base64.b64decode(signature['secret'], validate=True)


class Receiver(BaseHTTPRequestHandler):
    def log_message(self, *args):
        return

    def send(self, code, payload=None):
        data = b'' if payload is None else json.dumps(payload).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        return hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + ctx['peer'])

    def do_GET(self):
        if not self.authorized() or urlsplit(self.path).path != '/api/verification/items':
            return self.send(403)
        self.send(200, dict(items=list(snapshot()['records'].values()), next_cursor=None))

    def do_POST(self):
        if not self.authorized():
            return self.send(403)
        raw = self.rfile.read(int(self.headers['Content-Length']))
        event = json.loads(raw)
        if self.path == '/api/verification/mapped':
            with lock:
                mapped.append(event)
            return self.send(204)
        message = SimpleNamespace(method='POST', url=api + self.path, headers=self.headers)
        verifier = HTTPMessageVerifier(signature_algorithm=algorithms.HMAC_SHA256, key_resolver=Signature())
        try:
            verified = verifier.verify(message, body=raw, require_components=COVER)
            assert len(verified) == 1
        except Exception as exc:
            print('signature', type(exc).__name__, flush=True)
            return self.send(403)
        with lock:
            identity = self.headers['Idempotency-Key']
            if identity not in events:
                item = event['data']
                if event['operation'] == 'delete':
                    records.pop(item['id'], None)
                else:
                    records[item['id']] = item
                events[identity] = event
        self.send(204)


def start():
    server = ThreadingHTTPServer(('127.0.0.1', 3832), Receiver)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
