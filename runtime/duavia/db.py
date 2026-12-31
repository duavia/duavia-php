import base64
import contextlib
import hashlib
import json
import os
import secrets
import ssl
import tempfile
import threading
import time
from pathlib import Path

import pymysql
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

HOME = Path(os.getenv('DUAVIA_HOME', '/var/lib/duavia'))
MASTER = Path(os.getenv('DUAVIA_MASTER', '/run/secrets/master'))
ROOT = Path(__file__).parent
LOCK = threading.RLock()
STATE = dict(exclusive=False, cdc='stopped', cdc_lag_ms=0, mysql=False)


class Fault(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code
        super().__init__(code)


class Db:
    def __init__(self, config=None, *, key=None):
        self._pool = {}
        key = MASTER.read_bytes() if key is None else key
        if len(key) != 32:
            raise Fault(503, 'invalid-master')
        self.key_id = hashlib.md5(key).hexdigest()
        self._aad = ('duavia.' + self.key_id).encode()
        self._cipher = AESGCM(key)
        self.config = config if config is not None else (
            json.loads(self.open(self.read('config'))) if self.exists('config') else {})

    def exists(self, name):
        return (HOME / name).is_file()

    def save(self, name, value):
        with tempfile.NamedTemporaryFile(dir=HOME, mode='w', delete=False) as out:
            out.write(value)
            out.flush()
            os.fsync(out.fileno())
        os.replace(out.name, HOME / name)

    def read(self, name):
        return (HOME / name).read_text().strip()

    def remove(self, name):
        (HOME / name).unlink(missing_ok=True)

    def seal(self, value):
        nonce = secrets.token_bytes(12)
        raw = nonce + self._cipher.encrypt(nonce, value.encode(), self._aad)
        return self.key_id + '.' + base64.urlsafe_b64encode(raw).decode()

    def open(self, value):
        from cryptography.exceptions import InvalidTag
        try:
            kid, separator, body = value.partition('.')
            if separator and kid != self.key_id:
                raise ValueError()
            raw = base64.b64decode(body if separator else value, altchars=b'-_', validate=True)
            return self._cipher.decrypt(raw[:12], raw[12:], self._aad if separator else b'duavia').decode()
        except (ValueError, InvalidTag) as err:
            raise Fault(400, 'invalid-seal') from err

    def tls(self):
        return ssl.create_default_context(cadata=self.config.get('mysqlCa') or None)

    def _connect(self, role, credentials=None):
        if role not in self._pool:
            c = self.config
            if not c:
                raise Fault(503, 'setup-required')
            login = credentials or c[role]
            self._pool[role] = pymysql.connect(
                host=c['host'], port=c['port'], database=c['database'], user=login['user'],
                password=login['password'], charset='utf8mb4', ssl=self.tls(),
                autocommit=True, cursorclass=pymysql.cursors.DictCursor, connect_timeout=6,
                init_command="SET SESSION time_zone='+00:00', transaction_isolation='REPEATABLE-READ'")
        return self._pool[role]

    def sql(self):
        return self._connect('runtime')

    def dml(self):
        return self._connect('dml')

    def install(self):
        if 'install' not in self._pool:
            raise Fault(403, 'migration-credential-required')
        return self._pool['install']

    def migration(self, user, password):
        self.clear_migration()
        self._connect('install', dict(user=user, password=password))

    def clear_migration(self):
        if 'install' in self._pool:
            self._pool.pop('install').close()

    @contextlib.contextmanager
    def _tx(self, conn):
        conn.begin()
        try:
            yield conn
            conn.commit()
        except BaseException:
            if conn.open:
                conn.rollback()
            raise

    def tx(self):
        return self._tx(self.sql())

    def tx_dml(self):
        return self._tx(self.dml())

    def close(self):
        for conn in self._pool.values():
            if conn.open:
                conn.close()
        self._pool.clear()

    def ready(self):
        return self.exists('config')

    def exclusive(self):
        return STATE['exclusive']

    def running(self):
        return self.exclusive() and not self.exists('paused') and STATE['cdc'] != 'reconciliation_required'

    def status(self):
        return {**STATE, 'running': self.running(), 'paused': self.exists('paused'), 'configured': self.ready()}

    def update_status(self, **kwargs):
        with LOCK:
            STATE.update(kwargs)

    def pause(self, paused):
        if not self.exclusive():
            raise Fault(503, 'not-exclusive')
        if paused:
            self.save('paused', '1')
        elif STATE['cdc'] == 'reconciliation_required' or self.exists('reconcile'):
            raise Fault(409, 'reconciliation-required')
        else:
            self.remove('paused')

    def reconcile(self):
        if not self.exclusive() or not self.exists('paused'):
            raise Fault(409, 'pause-required')
        self.remove('reconcile')
        self.update_status(cdc='stopped')

    def metadata(self):
        return json.loads(self.open(self.read('metadata')))

    def set_metadata(self, data):
        self.save('metadata', self.seal(json.dumps(data, default=str)))

    def consume(self, token):
        with LOCK:
            if not self.exists('enrollment'):
                raise Fault(403, 'invalid-enrollment')
            data = json.loads(self.open(self.read('enrollment')))
            if time.time() > data['expires'] or not secrets.compare_digest(token, data['token']):
                raise Fault(403, 'invalid-enrollment')
            self.remove('enrollment')


def get_db():
    db = Db()
    try:
        yield db
    finally:
        db.close()
