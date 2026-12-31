import json
import os
import shutil
import signal
import ssl
import subprocess
import sys
import time
from pathlib import Path

import pymysql
from queue_store import root

dev = root.parent
state = root / 'state'
accounts = json.loads((dev / 'private/verification-db.json').read_text())
ca = (dev / 'private/mysql-ca.pem').read_text()


def reset(create=False):
    if (state.resolve() != root / 'state' or state.is_symlink() or
            accounts['roles']['install']['user'] != 'duavia_verify_install'):
        raise RuntimeError('invalid verification environment')
    (root / 'routing').unlink(missing_ok=True)
    (root / 'routing.next').unlink(missing_ok=True)
    if state.exists():
        shutil.rmtree(state)
    with pymysql.connect(**accounts['roles']['install'], host='127.0.0.1', port=3320,
                         ssl=ssl.create_default_context(cadata=ca), connect_timeout=8) as conn, conn.cursor() as cur:
        cur.execute('SELECT @@server_uuid')
        if cur.fetchone()[0] != accounts['uuid']:
            raise RuntimeError('invalid verification server')
        cur.execute('DROP DATABASE IF EXISTS `duavia_verify`')
        if create:
            cur.execute('CREATE DATABASE `duavia_verify` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin')
            state.mkdir(mode=0o700)


def start():
    import provision
    import logic_boot
    from duavia.db import Db, HOME
    if HOME != state or provision.STATE != state or os.environ['DUAVIA_BIND'] != '127.0.0.3':
        raise RuntimeError('unexpected home')
    provision.DATABASE = 'duavia_verify'
    provision.ADDRESS['port'] = 3320
    db = Db()
    try:
        provision.install(db, accounts, ca)
        db.remove('token')
    finally:
        db.close()
    logic_boot.prepare()
    bundle = state / 'roots.pem'
    roots = Path(ssl.get_default_verify_paths().cafile).read_bytes()
    bundle.write_bytes(roots + b'\n' + (state / 'server.crt').read_bytes())
    return subprocess.Popen([sys.executable, '-B', '-m', 'duavia'], cwd=dev,
                            env=dict(os.environ, SSL_CERT_FILE=str(bundle)), start_new_session=True,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_ready(process):
    from suite import cli
    end = time.monotonic() + 75
    while time.monotonic() < end and process.poll() is None:
        try:
            if cli('status')['cdc'] == 'running':
                return
        except (OSError, ValueError, RuntimeError):
            pass
        time.sleep(1)
    raise RuntimeError('verification service offline')


def stop(process):
    if process is not None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(12)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        except ProcessLookupError:
            pass
