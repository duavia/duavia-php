import json
import logging
import signal
import socketserver
from contextlib import closing
from datetime import date
from decimal import Decimal
from threading import BoundedSemaphore
import pymysql
from . import admin, mcp, portal, setup, rest_mapping, network
from .access import Access
from .db import Db, Fault, HOME
from .engine import Engine
from .formats import unique
from .inbox import Inbox
from .mapped_input import receive_mapped
from .mcp_tools import request_status
from .openapi import OpenApi
from .workers import Workers


def run_job(db, command, args):
    if command == "install":
        return setup.setup(db, *args)
    if command == "maintenance":
        return setup.cli(db, *args)
    if not db.ready() or not db.exclusive():
        raise Fault(503, "not-exclusive")
    if command == "validateProfile":
        return rest_mapping.validate_profile(db, *args)
    if command == "manage":
        return admin.console(db, *args)
    if not db.running():
        raise Fault(503, "unavailable")
    if command == "contract":
        return OpenApi(db).generate(*args)
    if command == "requestStatus":
        return request_status(db, *args)
    if command == "mcp":
        return mcp.serve(db, *args, run_job)
    if command == "portal":
        return portal.serve(db, *args)
    if command == "receive":
        return Inbox(db).receive(*args)
    if command == "event":
        return Inbox(db).receive_event(*args)
    if command in ("networkContract", "networkEvent", "networkWake"):
        return network.job(db, command, args)
    if command == "map":
        return receive_mapped(db, *args)
    acl = Access(db)
    engine = Engine(db, acl)
    scope, connection, key, *params = args
    op = "export" if command == "project" else "read"
    definition, fields = acl.grant(scope, connection, key, op)
    with db.tx():
        if command == "one":
            return engine.one(definition, scope, connection, params[0], fields)
        if command == "scan":
            filters, sort, after, limit = params
            rules = acl.filters(scope, connection, definition, op, fields, filters)
            return engine.page(definition, scope, connection, op, fields, rules, sort, after, limit)
        if command == "project":
            return [engine.project(definition, scope, connection, item["local_key"], data, fields)
                    for item in params[0] for data in (json.loads(item["data"]),)
                    if all(acl.matches(scope, connection, key, direction, operation, data)
                           for direction, operation in (("inbound","read"), ("inbound","export"), ("outbound","export")))]
    raise Fault(404, "unknown-job")


def scalar(value):
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return int(value) if value == int(value) else float(value)
    if isinstance(value, bytes):
        return value.decode()
    raise TypeError()


class Job(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            self.connection.settimeout(285)
            frame = self.rfile.readline(16 * 1024 * 1024)
            if not frame.endswith(b"\n"):
                raise Fault(413, "limit")
            command, args = json.loads(frame, object_pairs_hook=unique)
            with closing(Db()) as db:
                result = run_job(db, command, args)
            message = json.dumps([200, result], default=scalar, allow_nan=False)
        except Fault as exc:
            message = json.dumps([exc.status, exc.code])
        except pymysql.IntegrityError:
            message = '[409,"constraint"]'
        except (TypeError, ValueError, KeyError, IndexError):
            message = '[422,"invalid"]'
        except Exception as exc:
            logging.error("Job failed %s", type(exc).__name__)
            message = '[503,"unavailable"]'
        self.wfile.write(message.encode())


class WorkServer(socketserver.ThreadingUnixStreamServer):
    request_queue_size = 64
    should_exit = False

    def __init__(self):
        self.path = HOME / "jobs.sock"
        self.path.unlink(missing_ok=True)
        self.capacity = BoundedSemaphore(32)
        super().__init__(str(self.path), Job)
        self.timeout = .5

    def process_request(self, request, address):
        self.capacity.acquire()
        try:
            super().process_request(request, address)
        except BaseException:
            self.capacity.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.capacity.release()

    def run(self):
        def stop(*_):
            self.should_exit = True
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        workers = Workers()
        workers.start()
        try:
            while not self.should_exit:
                self.handle_request()
        finally:
            self.server_close()
            self.path.unlink(missing_ok=True)
            workers.stop()
