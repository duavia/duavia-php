import secrets

from commerce_api import check
from commerce_cleanup import cleanup, persist, prepare, received, recover, restore
from commerce_contacts import Contact
from suite import admin, ctx, define, execute, one, rows, sql, until


key = 'dvshop'


def model():
    if not ctx.get(key):
        execute(sql, """CREATE TABLE dvshop (
            id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
            label VARCHAR(100) NOT NULL, basis VARCHAR(32) NOT NULL, authority VARCHAR(32) NOT NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
        define(key, extra={'basis': 32, 'authority': 32})
        ctx[key] = True
    check(not rows(sql, 'SELECT id FROM dvshop LIMIT 1'), 'unclean commerce source')


def configure(contact, suffix):
    link = admin('connection', dict(channel='https', connection_key=key + contact.name + suffix,
                                    destination=contact.origin))
    conn = link['connection_id']
    credential = dict(kind=contact.name, connection_id=conn, material=contact.token)
    if contact.consumer:
        credential['consumer'] = contact.consumer
    admin('credential', credential)
    routes = admin('restMappings', dict(connection_id=conn))['connectors'][contact.name]['operations']
    scope = dict(connection_id=conn, object_key=key)
    admin('permission', dict(**scope, direction='inbound', operation='read', fields=['id', *contact.fields]))
    for op, fields in [('create', contact.fields), ('update', contact.update_fields)]:
        route = routes[op]
        grant = dict(**scope, direction='outbound', operation=op)
        admin('permission', dict(**grant, fields=['id', *fields]))
        admin('restMapping', dict(**grant, method=route['method'], path=route['path'], fields=fields,
                                  format='json', root='', connector=contact.name))
    return conn


def delivery(conn, operation):
    items = rows(sql, """SELECT d.status,d.error_code FROM ixl_deliveries d
        JOIN ixl_outbox o ON o.scope_id=d.scope_id AND o.event_id=d.event_id
        WHERE d.destination_id=%s AND o.object_key=%s AND o.operation=%s""", conn, key, operation)
    if not items:
        return False
    check(len(items) == 1, 'duplicate commerce delivery')
    status = items[0]['status']
    if status in ('pending', 'processing', 'retry'):
        return False
    check(status == 'accepted', 'commerce ' + operation + ' delivery failed')
    return True


def run(name):
    check(name in ('salesforce', 'shopify', 'hubspot', 'woocommerce', 'sap'), 'unknown commerce service')
    restore(name)
    suffix = secrets.token_hex(8)
    contact = Contact(name, suffix)
    model()
    conn = configure(contact, suffix)
    job = prepare(contact, suffix)
    local = None
    try:
        count, local = execute(sql, 'INSERT INTO dvshop(label,basis,authority) VALUES(%s,%s,%s)',
                               contact.marker, contact.create['basis'], contact.create['authority'])
        check(count == 1 and local, 'commerce insert failed')
        until(lambda: delivery(conn, 'create'), 65)
        job['sent'] = True
        persist(job)
        rid = one("""SELECT remote_id FROM ixl_connector_ids
                  WHERE connection_id=%s AND object_key=%s AND connector=%s""", conn, key, name)['remote_id']
        received(job, rid)
        until(lambda: contact.verify(rid, False), 30)
        count, _ = execute(sql, 'UPDATE dvshop SET label=%s WHERE id=%s', contact.updated, local)
        check(count == 1, 'commerce update failed')
        until(lambda: delivery(conn, 'update'), 65)
        until(lambda: contact.verify(rid, True), 30)
    finally:
        try:
            admin('connectionState', dict(connection_id=conn, active=False))
            if local:
                execute(sql, 'DELETE FROM dvshop WHERE id=%s', local)
        finally:
            cleanup(contact, job)
