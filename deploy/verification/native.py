import json
import secrets
from contextlib import ExitStack
from urllib.parse import quote

import suite
from duavia.install_checks import source_config
from duavia.source_db import source_connection
from suite import admin, command, db, define, execute, grant, outbound, partner, recv, rows, sql, until


TABLES = {'postgresql': 'dvpg', 'sqlserver': 'dvsql', 'oracle': 'dvora'}
OPERATIONS = ('create', 'update', 'delete')


def configuration(driver):
    path = suite.root / 'native' / driver / 'source.json'
    config = source_config(json.loads(path.read_text()))
    expected = {
        'postgresql': dict(host='127.0.0.1', port=5439, database='dvverify'),
        'sqlserver': dict(dsn='DuaviaVerifySql'),
        'oracle': dict(host='localhost', port=52484, database='FREEPDB1')
    }[driver]
    expected.update(driver=driver, user='dvverify', writes=True)
    if not expected.items() <= config.items():
        raise RuntimeError(driver + ' invalid verification source')
    return config


def clear(name):
    with source_connection(db, write=True) as src:
        src.change('DELETE FROM ' + src.quote(name))
        src.change('DELETE FROM ixl_receipts')
    with source_connection(db) as src:
        for table in (src.quote(name), 'ixl_receipts'):
            if src.query('SELECT COUNT(*) AS n FROM ' + table)[0]['n']:
                raise RuntimeError('uncleared native source')


def recover():
    original = db.config
    try:
        with ExitStack() as cleanup:
            for driver, name in TABLES.items():
                cleanup.callback(clear_source, driver, name)
    finally:
        db.config = original


def clear_source(driver, name):
    db.config = dict(db.config, source=configuration(driver))
    clear(name)


def events(name):
    return rows(sql, """SELECT o.event_id,o.operation,d.status FROM ixl_deliveries d
        JOIN ixl_outbox o USING(event_id)
        WHERE d.destination_id=%s AND o.object_key=%s ORDER BY d.cdc_order""", suite.cid, name)


def position(name, config_id):
    info = admin('nativeCdcStatus')
    if (info.get('configuration_id') != config_id or info['driver'] != db.config['source']['driver']
            or info['problem'] or not info['position']):
        raise RuntimeError(name + ' CDC unavailable')
    return info['position'] if name in info['tracked'] else None


def publish(name, config_id):
    pk = external = None
    for index, op in enumerate(OPERATIONS):
        before = position(name, config_id)
        label = name + '-' + secrets.token_hex(8)
        with source_connection(db, write=True) as src:
            table, field, identity = map(src.quote, (name, 'label', 'id'))
            if op == 'create':
                pk = src.insert(name, {'label': label}, 'id')
            elif op == 'update':
                if src.change(f'UPDATE {table} SET {field}=%s WHERE {identity}=%s', label, pk) != 1:
                    raise RuntimeError(name + ' update failed')
            elif src.change(f'DELETE FROM {table} WHERE {identity}=%s', pk) != 1:
                raise RuntimeError(name + ' delete failed')

        def accepted():
            deliveries = events(name)
            if len(deliveries) <= index:
                return False
            if len(deliveries) != index + 1 or deliveries[index]['operation'] != op:
                raise RuntimeError(name + ' unexpected delivery')
            return deliveries[index] if deliveries[index]['status'] == 'accepted' else None

        delivery = until(accepted)
        after = position(name, config_id)
        if not before or not after or before == after:
            raise RuntimeError(name + ' CDC did not advance on ' + op)
        snapshot = recv()
        received = [e for e in snapshot['events'] if e['event_id'] == delivery['event_id']]
        if len(received) != 1 or received[0]['object_key'] != name or received[0]['operation'] != op:
            raise RuntimeError(name + ' remote event mismatch')
        records = snapshot['records']
        record = received[0]['data']
        if op == 'delete':
            if records or record['id'] != external:
                raise RuntimeError(name + ' remote delete failed')
            continue
        if op == 'create':
            external = record['id']
        if not external or record != {'id': external, 'label': label} or records != {external: record}:
            raise RuntimeError(name + ' remote data mismatch')
        if partner('objects/' + name + '/' + quote(external, safe='')) != record:
            raise RuntimeError(name + ' partner data mismatch')


def receive(name, config_id):
    alias = name + secrets.token_hex(8)
    before = position(name, config_id)
    expected = None
    for op in OPERATIONS:
        data = None if op == 'delete' else {'label': alias + '-' + op}
        result = command(op, data, alias, expected, name=name)
        if result['status'] != 'applied':
            raise RuntimeError(name + ' inbound ' + op + ' failed')
        with source_connection(db) as src:
            records = src.query('SELECT ' + src.quote('label') + ' FROM ' + src.quote(name))
        if records != ([data] if data else []):
            raise RuntimeError(name + ' source data mismatch on ' + op)
        expected = data

    def captured():
        current = position(name, config_id)
        planned = rows(sql, """SELECT operation FROM ixl_outbox
            WHERE object_key=%s AND origin_connection_id=%s AND planned_at IS NOT NULL""", name, suite.cid)
        return current and current != before and {r['operation'] for r in planned} == set(OPERATIONS)

    until(captured)
    if len(events(name)) != len(OPERATIONS) or recv()['records']:
        raise RuntimeError(name + ' inbound changes echoed to sender')


def run(driver):
    name = TABLES[driver]
    config = configuration(driver)
    original = db.read('config')
    active = json.loads(db.open(original))
    if active['database'] != 'duavia_verify' or admin('nativeCdcStatus')['enabled']:
        raise RuntimeError('invalid native verification state')
    execute(sql, "UPDATE ixl_objects SET status='paused' WHERE status='active'")
    recv('/items', [])
    with ExitStack() as cleanup:
        cleanup.callback(setattr, db, 'config', db.config)
        db.config = dict(active, source=config)
        db.save('config', db.seal(json.dumps(db.config)))
        cleanup.callback(db.save, 'config', original)
        cleanup.callback(clear, name)
        clear(name)
        cleanup.callback(execute, sql, "UPDATE ixl_objects SET status='paused' WHERE object_key=%s", name)
        define(name)
        for op in ('read', 'export', *OPERATIONS):
            grant(op, name)
        for op in OPERATIONS:
            outbound(op, name)
        settings = {'enabled': True}
        if driver == 'postgresql':
            settings.update(slot='dvverify_slot', publication='dvverify_pub')
        config_id = admin('nativeCdcSave', settings)['configuration_id']
        cleanup.callback(admin, 'nativeCdcSave', dict(enabled=False, configuration_id=config_id))
        until(lambda: position(name, config_id))
        publish(name, config_id)
        receive(name, config_id)
