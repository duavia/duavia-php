import hashlib

from pymysql.err import IntegrityError

from . import connectors
from .db import Fault


class Contact:
    def __init__(self, db, job, connector, event):
        self.db = db
        self.key = connector
        self.operation = event["operation"]
        endpoint = hashlib.md5(job["routed_to"].rstrip("/").encode()).hexdigest()
        self.alias = event["data"]["id"]
        self.identity = (job["scope_id"], job["destination_id"], event["object_key"], connector, endpoint, self.alias)
        with db.sql().cursor() as cur:
            cur.execute("""SELECT remote_id FROM ixl_connector_ids WHERE scope_id=%s AND connection_id=%s
                           AND object_key=%s AND connector=%s AND endpoint_id=%s AND external_id=%s""", self.identity)
            row = cur.fetchone()
        self.created = bool(row and self.operation == "create")
        self.remote = row["remote_id"] if row else self.alias

    def complete(self, response):
        status = response.status
        if status == 202:
            return "failed", status, "connector-pending", 0
        try:
            raw = response.read(1048577)
            if len(raw) > 1048576:
                raise ValueError("connector-response")
            identifier = connectors.identifier(self.key, self.operation, raw)
            if identifier is not None:
                remote = connectors.remote_id(self.key, identifier)
                if self.operation == "update":
                    if remote != connectors.remote_id(self.key, self.remote):
                        raise ValueError("connector-id")
                else:
                    with self.db.sql().cursor() as cur:
                        cur.execute("""INSERT INTO ixl_connector_ids(scope_id,connection_id,object_key,connector,
                                     endpoint_id,external_id,remote_id) VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                                    (*self.identity, remote))
        except BlockingIOError:
            return "retry", status, "connector-throttled", 0
        except ValueError:
            return "failed", status, "connector-response", 0
        except IntegrityError:
            raise Fault(409, "connector-identity") from None
        return "accepted", status, None, 0
