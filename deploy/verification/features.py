import uuid
from urllib.parse import quote

from suite import admin, api, cid, cli, command, ctx, execute, grant, key, one, outbound, partner, recv, request, sql, status, until

obj = 'objects/' + key
pair = dict(connection_id=cid, object_key=key)


def permissions():
    request('/api/'+obj, origin=api, expect=(401,))
    for op in ctx['ops']:
        grant(op)
    for op in ('create', 'update', 'delete', 'export'):
        outbound(op)
    assert partner(obj)['items'] == []


def contract():
    paths = partner('openapi.json')['paths']
    assert {'get', 'post'} <= paths['/'+obj].keys()
    assert any(p.startswith('/'+obj+'/') and {'patch','delete'} <= spec.keys() for p,spec in paths.items())


def portal():
    assert b'<html' in request('/api/portal/', origin=api)[0].lower()
    assert key+'.create' in [item['name'] for item in partner('portal/operations')]


def preview():
    return dict(name=key+'.create', arguments={'data': {'label': 'preview'}})


def sandbox():
    assert partner('portal/sandbox', preview())['allowed']
    assert not partner(obj)['items']


def scenarios():
    cases = [dict(**preview(), expect='allowed'), dict(name=key+'.denied', arguments={}, expect='denied')]
    assert [r['passed'] for r in partner('portal/tests', dict(cases=cases))['results']] == [True, True]


def mysql():
    assert cli('status')['cdc'] == 'running'
    execute(sql, "INSERT INTO dvcheck(label) VALUES(%s)", 'outbound')
    def received():
        return next((r for r in recv()['records'].values() if r.get('label') == 'outbound'), None)
    row = until(received)
    assert partner(obj+'/'+quote(row['id'], safe='')) == row
    ctx['row'] = row


def webhook():
    assert any(e['operation'] == 'create' and e['data'] == ctx['row'] for e in recv()['events'])
    def delivered():
        return one("SELECT COUNT(*) n FROM ixl_deliveries WHERE destination_id=%s AND status='accepted'", cid)['n']
    assert until(delivered) == 1


def exchange():
    alias = 'inbound'
    assert command('create', {'label':'inserted'}, alias)['status'] == 'applied'
    assert command('update', {'label':'changed'}, alias, {'label':'inserted'})['status'] == 'applied'
    assert one("SELECT COUNT(*) n FROM dvcheck WHERE label='changed'")['n'] == 1
    assert command('delete', external=alias, expected={'label':'changed'})['status'] == 'applied'
    assert partner(obj)['items'] == [ctx['row']]


def idempotency():
    idem = str(uuid.uuid4())
    data = dict(external_id='once', data={'label':'once'})
    first = partner(obj, data, idem=idem, expect=(202,))['request_id']
    assert first == partner(obj, data, idem=idem, expect=(202,))['request_id']
    assert status(first)['status'] == 'applied'
    assert one("SELECT COUNT(*) n FROM dvcheck WHERE label='once'")['n'] == 1
    assert command('delete', external='once', expected={'label':'once'})['status'] == 'applied'


def conflicts():
    event = command('update', {'label':'unexpected'}, ctx['row']['id'], {'label':'stale'})
    assert event['status'] == 'conflict'
    assert partner(obj+'/'+quote(ctx['row']['id'],safe='')) == ctx['row']


def export():
    batch = admin('initialExport', pair)
    assert status(batch['request_id'])['status'] == 'applied'
    path = 'exports/' + batch['batch_id']
    until(lambda: partner(path)['accepted'] == 1)
    assert partner(path+'/items')['items'] == [ctx['row']]


def history():
    items = partner('portal/history')['items']
    assert any(item['object_key'] == key and item['status'] == 'accepted' for item in items)


def reconciliation():
    run = admin('reconciliationStart', dict(**pair, path='/items'))
    def done():
        data = admin('reconciliationResults', dict(run_id=run['run_id']))['run']
        return data if data['status'] not in ('partner','local') else None
    outcome = until(done)
    assert outcome['status'] == 'completed' and int(outcome['equal_count']) == 1 and not int(outcome['changed_count'])


def impact():
    items = admin('impactRun', dict(table=key,column='label',change='dropColumn'))['objects']
    assert any(item['object_key'] == key and item['status'] == 'affected' and item['connections'] for item in items)


def masking():
    try:
        grant('read', masks={'label': {'op':'mask', 'keep':2}})
        assert partner(obj)['items'][0]['label'] == '***nd'
    finally:
        grant('read')


def transformations():
    route = dict(**pair, direction='outbound', operation='update', method='POST', path='/mapped',
                 fields={'label':'name'}, format='json', root='',
                 transforms={'label':dict(op='if',equals='after',yes='mapped',no='invalid')})
    admin('restMapping',route)
    try:
        assert execute(sql, "UPDATE dvcheck SET label='after' WHERE label='outbound'")[0] == 1
        assert until(lambda: recv()['mapped']) == [{'name':'mapped'}]
    finally:
        admin('restMapping',dict(**route,remove=True))


def marketplace():
    connectors = admin('restMappings',dict(connection_id=cid))['connectors']
    for name in ('salesforce','shopify','hubspot','sap','woocommerce'):
        assert {'create','update'} <= connectors[name]['operations'].keys()
        assert connectors[name]['fields'] and connectors[name]['auth']


cases = dict(permissions=permissions,api=contract,portal=portal,sandbox=sandbox,scenarios=scenarios,
             mysql=mysql,webhook=webhook,exchange=exchange,idempotency=idempotency,conflicts=conflicts,
             export=export,history=history,reconciliation=reconciliation,schemaImpact=impact,
             masking=masking,transformations=transformations,marketplace=marketplace)
