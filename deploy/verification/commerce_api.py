import base64
import json
import re
from urllib.parse import urlencode, urlsplit

from urllib3 import HTTPSConnectionPool, Timeout
from urllib3.exceptions import HTTPError

from duavia import connectors
from suite import Unavailable, dev, readvault


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def pool(url):
    check(url.scheme == 'https' and url.hostname and not url.username and not url.password and
          not url.fragment and url.port in (None, 443, 44300, 44309), 'invalid commerce endpoint')
    return HTTPSConnectionPool(url.hostname, port=url.port or 443, cert_reqs='CERT_REQUIRED',
                               timeout=Timeout(connect=6, total=25))


def exchange(client, method, path, headers, body, expected):
    try:
        with client.urlopen(method, path, headers=headers, body=body, retries=False, redirect=False,
                            preload_content=False) as response:
            check(response.status in expected, f'commerce {method} HTTP {response.status}')
            if response.status == 404:
                return None
            data = response.read(1048577)
            check(len(data) <= 1048576, 'commerce response too large')
            return json.loads(data) if data else {}
    except (HTTPError, OSError, ValueError):
        raise RuntimeError('invalid commerce response or transport failure') from None


def oauth(name, host, cfg):
    form = {'grant_type': 'client_credentials'}
    headers = {'Content-Type': 'application/x-www-form-urlencoded', 'Accept': 'application/json'}
    if name == 'sap':
        url = urlsplit(cfg['token_url'])
        pair = (cfg['client'] + ':' + cfg['secret']).encode()
        headers['Authorization'] = 'Basic ' + base64.b64encode(pair).decode()
        if cfg.get('scope'):
            form['scope'] = cfg['scope']
    else:
        path = '/services/oauth2/token' if name == 'salesforce' else '/admin/oauth/access_token'
        url = urlsplit('https://' + host + path)
        form.update(client_id=cfg['client'], client_secret=cfg['secret'])
    with pool(url) as client:
        endpoint = url.path + ('?' + url.query if url.query else '')
        reply = exchange(client, 'POST', endpoint, headers, urlencode(form).encode(), (200,))
    if name == 'salesforce':
        check(reply.get('instance_url') == 'https://' + host, 'Salesforce instance mismatch')
    check(reply.get('access_token'), 'missing commerce access token')
    return reply['access_token']


def account(name):
    if name == 'woocommerce':
        path = dev / 'qa' / 'woo' / 'access.json'
        if not path.is_file():
            raise Unavailable('isolated WooCommerce store missing')
        cfg = json.loads(path.read_text())
    else:
        cfg = readvault().get(name)
    if not cfg:
        raise Unavailable(name + ' credentials missing')
    if name == 'sap':
        keys = ('host', 'grouping', 'authorization', 'delete_path')
        access = cfg.get('token') or all(cfg.get(k) for k in ('token_url', 'client', 'secret'))
        if cfg.get('dedicated') is not True or not access or not all(cfg.get(k) for k in keys):
            raise Unavailable('dedicated SAP tenant with write and deletion access required')
        path = cfg['delete_path']
        check(path.startswith('/') and path.count('{id}') == 1 and '//' not in path and
              '..' not in path and '?' not in path and '#' not in path, 'invalid SAP cleanup endpoint')
    return cfg


class API:
    def __init__(self, name):
        self.name = name
        self.cfg = cfg = account(name)
        self.host = 'api.hubapi.com' if name == 'hubspot' else cfg['host']
        check(re.fullmatch(r'[A-Za-z0-9.-]+(?::[0-9]+)?', self.host), 'invalid commerce host')
        if name == 'woocommerce':
            check(self.host == 'dev-api.duavia.eu', 'unexpected WooCommerce origin')
        self.origin = 'https://' + self.host
        if name in ('salesforce', 'shopify') or name == 'sap' and cfg.get('token_url'):
            self.token = oauth(name, self.host, cfg)
        else:
            self.token = cfg['token']
        self.consumer = cfg.get('consumer')
        secret = connectors.credentials(name, self.token, self.consumer)
        self.headers = connectors.authentication(name, secret)
        self.path = connectors.settings(name, 'create')['path']

    def call(self, path, method='GET', data=None, expected=(200,)):
        headers = dict(self.headers, Host=self.host, Accept='application/json')
        body = None
        if data is not None:
            headers['Content-Type'] = 'application/json'
            body = json.dumps(data).encode()
        with pool(urlsplit(self.origin)) as client:
            if self.name == 'sap' and method == 'DELETE':
                status = connectors.csrf(client, self.path, headers)
                check(status is None, 'SAP cleanup CSRF failed')
                headers['If-Match'] = '*'
            return exchange(client, method, path, headers, body, expected)
