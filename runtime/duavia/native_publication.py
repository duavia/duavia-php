import json
from time import time
from .access import evaluate
from .binlog import configuration
from .events import publish
from .mysql_catalog import rows
from .native_worker import worker
from .publication import Publication
from .shape import require


def recipients(db, event, data):
    options = rows(db, """SELECT c.connection_id,c.destination,c.channel,c.topic_arn,c.queue_url,
        p.direction,p.operation,p.fields,p.record_filter
        FROM ixl_permissions p JOIN ixl_connections c USING(scope_id,connection_id)
        JOIN ixl_scopes s ON c.scope_id=s.scope_id
        WHERE p.scope_id=%s AND p.object_key=%s AND c.status='active' AND s.status='active'
        AND ((p.direction='inbound' AND p.operation IN ('read','export'))
        OR (p.direction='outbound' AND p.operation=%s))
        AND (c.destination IS NOT NULL OR (c.channel='aws' AND c.topic_arn IS NOT NULL)
        OR (c.channel='cloudflare' AND c.queue_url IS NOT NULL)) ORDER BY c.connection_id FOR SHARE""",
        event['scope_id'], event['object_key'], event['operation'])
    targets, routes = {}, {}
    for row in options:
        if row['record_filter'] and not evaluate(json.loads(row['record_filter']), data):
            continue
        key = row['connection_id']
        routes[key] = row
        target = targets.setdefault(key, {'id': key, 'send': [], 'read': [], 'export': []})
        target['send' if row['direction'] == 'outbound' else row['operation']] = json.loads(row['fields'])
    return list(targets.values()), routes


def record(db, channel, command):
    with db.tx() as conn, conn.cursor() as cur:
        event_id = command['id']
        service = Publication(db)
        loaded = service.load_event(cur, event_id)
        if not loaded:
            return None
        event, definition, data = loaded
        key = event['object_key']
        ops = definition['operations']
        targets, routes = recipients(conn, event, data)
        channel.reply(operation=event['operation'], origin=event['origin_connection_id'],
                      destination=event['destination_id'], fields=ops.get('read', {}).get('fields', []),
                      exportFields=ops.get('export', {}).get('fields', []), targets=targets)
        while (item := channel.receive('emit', 'planned'))['type'] == 'emit':
            cid = item['id']
            fields = set(item['fields'])
            require(cid in routes and 'id' in fields and cid != event['origin_connection_id']
                    and event['destination_id'] in (None, cid), 'connector-target')
            require(fields <= service.fields(event['scope_id'], cid, key, event['operation'], data, definition),
                    'connector-fields')
            service.enqueue(cur, event, definition, data, routes.pop(cid), fields)
            channel.reply(ok=True)
        position = {k: command[k] for k in ('file', 'pos', 'row')}
        service.planned(cur, event_id, position)
        return event['scope_id']


def capture(reader, connector, file, pos):
    db = reader.db
    with worker(db, connector, configuration(db, file, pos)) as channel:
        db.update_status(cdc='running', cdc_lag_ms=0)
        while True:
            command = channel.receive('event', 'checkpoint')
            if command['type'] == 'event':
                scope = record(db, channel, command)
                if scope is None:
                    channel.reply(skip=True)
                    continue
                publish(scope)
            else:
                reader.checkpoint(command['file'], command['pos'], command.get('ddl'))
                db.update_status(cdc='running', cdc_lag_ms=max(0, int((time() - command['timestamp']) * 1000)))
            channel.reply(ok=True)
