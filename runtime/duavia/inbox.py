import json
import secrets
from .access import Access
from .db import Fault
from .events import publish
from .identities import parse_field
from .shape import Shape, require
from .mysql_catalog import rows
from .network import active as network_active


def identifier():
    return secrets.token_urlsafe(24)


def valid_id(value, size=96):
    require(isinstance(value, str) and 0 < len(value) <= size and value.isprintable(), 'invalid-id')
    return value


def document(value, allowed=None):
    require(isinstance(value, dict) and (allowed is None or value.keys() <= allowed), 'invalid-document')
    return value


def _insert(cur, request_id, scope, connection, idem, key, op, remote, data, expected,
            root=None, correlation=None, event=None, result=None):
    fingerprint=json.dumps([key,op,remote,data,expected,root,event],sort_keys=True,separators=(',',':'),allow_nan=False)
    statement="""INSERT INTO ixl_inbox
        (request_id,scope_id,connection_id,idempotency_key,fingerprint,root_event_id,correlation_id,
         object_key,external_id,operation,data,expected,result)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"""
    if result is None:
        statement+=" ON DUPLICATE KEY UPDATE request_id=request_id"
    cur.execute(statement, (request_id,scope,connection,idem,fingerprint,root,correlation or identifier(),
                           key,remote,op,json.dumps(data),json.dumps(expected),json.dumps(result) if result else None))
    return fingerprint


class Inbox:
    def __init__(self, db):
        self.db = db
        self.acl = Access(db)

    def receive_event(self, scope, connection, idem, event, *, network=False):
        document(event, {'event_id','root_event_id','correlation_id','delivery_id','object_key','operation','expected','data'})
        require(event.get('event_id') == idem, 'event-id')
        for field in ('event_id','correlation_id','delivery_id','root_event_id'):
            valid_id(event.get(field))
        key, op = valid_id(event.get('object_key'), 48), event.get('operation')
        require(op in ('create','update','delete'), 'event-operation')
        definition, fields = self.acl.grant(scope,connection,key,op)
        data = document(event.get('data'), fields | self.acl.fields(scope,connection,key,'inbound','read') | {'id'})
        remote = valid_id(data.get('id'),160)
        relay = rows(self.db.sql(), "SELECT relay FROM ixl_connections WHERE scope_id=%s AND connection_id=%s",
                     scope,connection)[0]['relay']
        changes = {k:v for k,v in data.items() if k in fields and k!='id' and op!='delete'}
        root = event['root_event_id'] if relay else None
        return self.receive(scope,connection,idem,key,op,remote,changes,event.get('expected',{}),
                            root,event['correlation_id'],event,network=network)

    def check(self, scope, connection, key, op, data, expected):
        require(op in ('create','update','delete'), 'event-operation')
        definition, fields = self.acl.grant(scope,connection,key,op)
        shape = Shape(definition)
        rule = shape.operations[op]
        if not definition.get('writesConfirmed') or data.keys()-fields:
            raise Fault(403,'field-denied')
        require(op!='update' or data, 'empty-update')
        require(op!='delete' or not data, 'delete-fields')
        require(set(rule.get('required',[])) <= data.keys(), 'missing-required')
        required = set(rule.get('expected',[]))
        require(required <= expected.keys(), 'missing-expected')
        permitted = required | set(rule.get('expectedOnChange',[]))
        if expected.keys() - (permitted & self.acl.fields(scope,connection,key,'inbound','read')):
            raise Fault(403,'expected-denied')
        for group in (data,expected):
            for field,value in group.items():
                if field in data and not shape.fields[field].get('target'):
                    raise Fault(403,'read-only')
                parse_field(shape.fields[field],value)

    def receive(self,scope,connection,idem,key,op,remote,data,expected,root=None,correlation=None,event=None,*,network=False):
        valid_id(idem,192)
        valid_id(key,48)
        if remote is not None:
            valid_id(remote,160)
        if not self.db.running():
            raise Fault(503,'unavailable')
        self.check(scope, connection, key, op, document(data), document(expected))
        request_id=identifier()
        with self.db.tx() as conn, conn.cursor() as cur:
            if network:
                network_active(cur, scope, connection)
            fingerprint=_insert(cur,request_id,scope,connection,idem,key,op,remote,data,expected,root,correlation,event)
            record=rows(conn,"""SELECT request_id,fingerprint,status,result FROM ixl_inbox
                WHERE scope_id=%s AND connection_id=%s AND idempotency_key=%s FOR UPDATE""",scope,connection,idem)[0]
            if record['fingerprint']!=fingerprint:
                raise Fault(409,'idempotency-conflict')
            if record['request_id']!=request_id:
                return json.loads(record['result']) if record['result'] else dict(request_id=record['request_id'],status=record['status'])
            if op=='create' and remote and not root and rows(conn,"""SELECT 1 FROM ixl_identity_map
                WHERE scope_id=%s AND connection_id=%s AND object_key=%s AND external_id=%s""",scope,connection,key,remote):
                raise Fault(409,'identity-conflict')
            result=dict(request_id=request_id,status='pending')
        publish(scope)
        return result
