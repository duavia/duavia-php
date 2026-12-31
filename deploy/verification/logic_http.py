import hmac
import json
import secrets
import ssl
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer

from duavia.db import Db, Fault
from duavia.mysql_catalog import execute
from logic_boot import apply
from suite import home


def update(document):
    database = Db()
    if database.config['database'] != 'duavia_verify':
        raise Fault(403, 'invalid verification database')
    try:
        with database.tx_dml() as connection:
            execute(connection, """INSERT INTO ixl_write_context(connection_id,scope_id,origin_connection_id,
                    correlation_id,root_event_id) VALUES(CONNECTION_ID(),%s,%s,%s,%s)""",
                    document['scope_id'], document['connection_id'], document['correlation_id'], document['root_event_id'])
            apply(connection, document, 'rest')
            execute(connection, 'DELETE FROM ixl_write_context WHERE connection_id=CONNECTION_ID()')
    finally:
        database.close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def process(self):
        if self.path != '/update' or self.headers.get_content_type() != 'application/json':
            return 400
        if not hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + self.server.token):
            return 401
        length = int(self.headers.get('Content-Length', '0'))
        if not 0 < length <= 16384:
            return 413
        document = json.loads(self.rfile.read(length))
        if (document['request_id'] != self.headers.get('Idempotency-Key')
                or document['correlation_id'] != self.headers.get('IXL-Correlation-Id')):
            return 400
        update(document)
        return 204

    def do_POST(self):
        try:
            status = self.process()
        except Fault as fault:
            status = fault.status
        except (ValueError, KeyError, TypeError):
            status = 400
        self.send_response(status)
        self.send_header('Content-Length', '0')
        self.end_headers()


@contextmanager
def serve():
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(home / 'server.crt', home / 'server.key')
    with HTTPServer(('127.0.0.1', 3833), Handler) as server:
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        server.token = secrets.token_urlsafe(34)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield dict(target='https://127.0.0.1:3833/update', token=server.token)
        finally:
            server.shutdown()
            thread.join()
