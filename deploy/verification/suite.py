import base64
import http.client
import json
import os
import secrets
import ssl
import subprocess
import time
import urllib.parse
import uuid
from pathlib import Path

from duavia.db import Db
from duavia.mysql_catalog import execute, rows
from queue_store import root

dev = root.parent
home = root / 'state'
key = 'dvcheck'
ctx = {'ticket': secrets.token_urlsafe(36), 'peer': secrets.token_urlsafe(36)}
cid = None
db = Db()
if db.config['database'] != 'duavia_verify' or db.config['port'] != 3320 or Path(os.environ['DUAVIA_HOME']) != home:
    raise RuntimeError('invalid test database')
origin, api = db.config['adminOrigin'], db.config['apiOrigin']
login = json.loads((dev / 'private/verification-db.json').read_text())['roles']['install']
db.migration(**login)
sql = db.install()


class Unavailable(Exception):
    pass


def save():
    temporary = root / 'routing.next'
    temporary.write_text(json.dumps({k: ctx.get(k) for k in ('ticket', 'bearer')}))
    temporary.replace(root / 'routing')


def readvault():
    return json.loads(db.open((dev / 'private/duavia-test-accounts').read_text()))


def one(statement, *args):
    return rows(sql, statement, *args)[0]


def request(path, body=None, method=None, origin=origin, headers=None, expect=(200,)):
    h = {'Host': urllib.parse.urlsplit(origin).netloc, **(headers or {})}
    if origin in (api, db.config['adminOrigin']):
        h['X-Duavia-Verify'] = ctx['ticket']
    if body is not None:
        h['Content-Type'] = 'application/json'
        body = json.dumps(body).encode()
    if path.startswith('/setup/'):
        c = http.client.HTTPSConnection('127.0.0.3', 8080, timeout=30,
                                        context=ssl.create_default_context(cafile=home / 'server.crt'))
    else:
        c = http.client.HTTPSConnection(urllib.parse.urlsplit(origin).netloc, timeout=170)
    try:
        c.request(method or ('GET' if body is None else 'POST'), path, body, h)
        r = c.getresponse()
        raw = r.read()
        if r.status not in expect:
            code = json.loads(raw).get('code') if raw.startswith(b'{') else 'http'
            raise RuntimeError(path.split('?')[0], r.status, code)
        data = json.loads(raw) if raw and 'json' in r.getheader('Content-Type','') else raw
        return data, r.status, r.getheader('Location')
    finally:
        c.close()


def admin(action, body=None, expect=(200,)):
    headers = {'Origin': origin, 'Cookie': '__Host-duavia=' + ctx['session'], 'X-CSRF': ctx['csrf'], 'X-Scope': 'default'}
    return request('/admin/service/' + action, body or {}, headers=headers, expect=expect)[0]


def cli(action):
    return request('/setup/cli/' + action, {}, origin='https://localhost:8080', headers={'X-Duavia-CLI': db.read('cli')})[0]


def until(fn, seconds=28):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        val = fn()
        if val:
            return val
        time.sleep(.45)
    raise TimeoutError(fn.__name__)


def signin():
    save()
    payload = dict(name=key, ticket=ctx['ticket'], origin=origin, enroll=cli('enrollment')['enrollment'])
    code = Path(__file__).with_name('signin.cjs').read_text()
    result = subprocess.run(['node', '-e', code], cwd=dev/'cache/tmp', input=json.dumps(payload),
                            text=True, capture_output=True, timeout=85, check=True)
    ctx.update(json.loads(result.stdout))
    assert admin('session')['user'] == key


def define(name, extra=None):
    admin('refreshSchema', login)
    lengths = {'label': 100, **(extra or {})}
    fields = ['id', *lengths]
    ops = {'read': dict(fields=fields, filters=['label'], sort=['label']),
           'create': dict(fields=list(lengths), required=list(lengths)),
           'update': dict(fields=['label'], expectedOnChange=['label']),
           'delete': dict(fields=[], expected=['label']), 'export': dict(fields=fields)}
    definition = dict(key=name, label=name, root=name, relations=[], operations=ops, writesConfirmed=True,
                      identity=dict(localKey=['id'], mapping='perConnection', publicField='id'),
                      fields=[dict(key='id', type='string', source=name+'.id', mapping=name, nullable=False, readOnly=True),
                              *(dict(key=k, type='string', source=name+'.'+k, target=name+'.'+k, length=n,
                                     nullable=False, readOnly=False) for k,n in lengths.items())])
    admin('draft', dict(object_key=name, createOnly=True, definition=definition))
    plan = admin('plan', dict(object_key=name, **login))
    assert plan['dependencies'] == [name]
    admin('apply', dict(object_key=name, confirmed=True, plan=plan, **login))
    assert admin('designer', dict(object_key=name))['entry']['status'] == 'active'
    if name == key:
        ctx['ops'] = ops


def connect():
    global cid
    execute(sql, 'CREATE TABLE dvcheck (id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY, label VARCHAR(100) NOT NULL) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4')
    define(key)
    target = api + '/api/verification'
    cid = ctx['cid'] = admin('connection', dict(channel='https', connection_key=key, destination=target))['connection_id']
    ctx['bearer'] = admin('credential', dict(connection_id=cid, kind='bearer'))['secret']
    ctx['signature'] = admin('credential', dict(connection_id=cid, kind='signature'))
    admin('credential', dict(connection_id=cid, kind='outbound', material=ctx['peer']))
    save()
    assert one("SELECT destination FROM ixl_connections WHERE connection_id=%s", cid)['destination'] == target


def grant(op, name=key, masks=None):
    admin('permission', dict(connection_id=cid, object_key=name, direction='inbound', operation=op,
                             fields=ctx['ops'][op]['fields'], masks=masks or {}))


def outbound(op, name=key):
    admin('permission', dict(connection_id=cid, object_key=name, direction='outbound', operation=op, fields=['id','label']))


def partner(path, body=None, method=None, idem=None, expect=(200,)):
    headers = {'Authorization': 'Bearer ' + ctx['bearer']}
    if idem:
        headers['Idempotency-Key'] = idem
    return request('/api/' + path, body, method, api, headers, expect)[0]


def status(rid):
    def lookup():
        r = partner('requests/' + rid)
        return r if r['status'] not in ('processing', 'pending') else None
    return until(lookup)


def command(op, data=None, external=None, expected=None, idem=None, name=key):
    target = 'objects/' + name
    body = {'data': data}
    headers = {'Authorization': 'Bearer '+ctx['bearer'], 'Idempotency-Key': idem or str(uuid.uuid4())}
    if op == 'create' and external:
        body['external_id'] = external
    elif external:
        target += '/' + urllib.parse.quote(external, safe='')
    if op == 'delete':
        body = None
        headers['IXL-Expected'] = base64.urlsafe_b64encode(json.dumps(expected).encode()).decode().rstrip('=')
    elif expected:
        body['expected'] = expected
    method = dict(update='PATCH', create='POST', delete='DELETE')[op]
    return status(request('/api/' + target, body, method, api, headers, (202,))[0]['request_id'])


def recv(path='/', data=None):
    from receiver import snapshot
    return snapshot(path, data)
