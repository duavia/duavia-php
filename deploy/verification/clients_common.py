import os
import signal
import subprocess
import uuid
from contextlib import contextmanager

from suite import api, command, ctx, dev, key, partner, status

base = dev / 'verification/clients'
cache = dev / 'cache/verification'


def require(value, message):
    if not value:
        raise RuntimeError(message)


def environment(**values):
    return dict(PATH=os.environ['PATH'], HOME=str(dev), TMPDIR=str(dev / 'cache/tmp'),
                LANG='C.UTF-8', PYTHONDONTWRITEBYTECODE='1', **values)


def credentials():
    return dict(DUAVIA_API_URL=api + '/api', DUAVIA_TOKEN=ctx['bearer'])


def execute(args, cwd, env, data=None, timeout=90):
    result = subprocess.run(args, cwd=cwd, env=env, input=data, text=True,
                            capture_output=True, timeout=timeout)
    require(result.returncode == 0, f'{args[0]} {args[1]} exited {result.returncode}')
    return result.stdout.strip()


@contextmanager
def service(args, cwd, env, **pipes):
    with subprocess.Popen(args, cwd=cwd, env=env, start_new_session=True,
                          stderr=subprocess.DEVNULL, **pipes) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)


def read(external):
    return partner('objects/' + key + '/' + external)


def applied(result):
    require(result['status'] == 'applied', 'Command status ' + result['status'])


def verify(receipt, external, data):
    applied(status(receipt['request_id']))
    require(read(external) == {'id': external, **data}, 'Unexpected partner record after update')


@contextmanager
def record(client):
    external = uuid.uuid4().hex
    expected = {'label': client}
    applied(command('create', expected, external))
    try:
        require(read(external) == {'id': external, **expected}, 'Unexpected initial partner record')
        yield dict(external_id=external, data={'label': client + ' updated'}, expected=expected)
    finally:
        applied(command('delete', external=external, expected={'label': read(external)['label']}))
