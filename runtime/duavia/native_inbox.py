import json
import pymysql
from .access import Access
from .db import Fault
from .engine import Engine
from .events import publish
from .inbox import Inbox
from .jobs import reserve, finish
from .mysql_catalog import rows, execute
from .native_worker import Stopped


def locked(conn, task):
    records = rows(conn, """SELECT * FROM ixl_inbox WHERE scope_id=%s AND request_id=%s AND status='processing'
                         AND lease_id=%s AND lease_until>UTC_TIMESTAMP(6) FOR UPDATE""", *task)
    if not records:
        raise Stopped()
    return records[0]


def operation(db, channel, row):
    scope, cid, key, op = (row[k] for k in ('scope_id', 'connection_id', 'object_key', 'operation'))
    data, expected = json.loads(row['data']), json.loads(row['expected'])
    Inbox(db).check(scope, cid, key, op, data, expected)
    channel.reply(status='ok')
    channel.receive('write')
    access = Access(db)
    return Engine(db, access).write(access.definition(key), scope, cid, op, row['external_id'], data, expected,
                                    row['root_event_id'], row['correlation_id'], row['request_id'])


def denied(db, channel, task, error):
    retry = isinstance(error, pymysql.OperationalError) or isinstance(error, Fault) and error.status >= 500
    conflict = isinstance(error, pymysql.IntegrityError) or isinstance(error, Fault) and error.status == 409
    issue = error.code if isinstance(error, Fault) else 'storage-error'
    reason = 'retry' if retry else 'conflict' if conflict else 'rejected'
    channel.reply(status=reason)
    decision = channel.receive('finish')
    state = decision['status']
    with db.tx() as conn:
        row = locked(conn, task)
        if state == 'retry' and retry:
            execute(conn, """UPDATE ixl_inbox SET status='pending',lease_id=NULL,lease_until=NULL,
                       next_attempt_at=TIMESTAMPADD(SECOND,%s,UTC_TIMESTAMP(6)) WHERE request_id=%s""",
                    decision['delay'], row['request_id'])
        elif state in ('rejected', 'conflict'):
            finish(db, conn, row, dict(request_id=row['request_id'], status=state, problem=issue), False)
        else:
            raise OSError('connector-rejection')


def receive(db, channel):
    for _ in range(50):
        channel.receive('reserve')
        task = reserve(db)
        if not task:
            channel.reply(task=False)
            return
        failure = None
        try:
            with db.tx_dml() as conn:
                row = locked(conn, task)
                channel.reply(task=True, attempt=row['attempt_no'])
                channel.receive('authorize')
                try:
                    external = operation(db, channel, row)
                except (Fault, pymysql.MySQLError) as exc:
                    failure = exc
                    raise
                channel.reply(status='deferred' if external is None else 'ok')
                state = channel.receive('finish')['status']
                if external is not None and state == 'applied':
                    finish(db, conn, row, dict(status=state, request_id=row['request_id'], external_id=external))
                elif state != 'deferred' or external is not None:
                    raise OSError('connector-result')
        except (Fault, pymysql.MySQLError) as error:
            if failure is not error:
                raise
            denied(db, channel, task, error)
        publish(task[0])
        channel.reply(ok=True)
