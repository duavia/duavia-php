import json
import subprocess
from contextlib import contextmanager
from contextvars import ContextVar
from . import binlog

DISPATCH = ContextVar('duavia_dispatch', default=None)


def message(payload):
    data = json.dumps(payload, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()
    if len(data) >= 64 * 1024 * 1024:
        raise OSError('connector-limit')
    return data + b'\n'


def exchange(request):
    payload = dict(mode='delivery', action='http')
    payload.update(request)
    timeout = int(payload.get('timeout', 5)) + 5
    try:
        channel = DISPATCH.get()
        if channel is not None:
            channel.reply(**payload)
            return channel.read()
        job = subprocess.run([binlog.executable(binlog.connector())], input=message(payload),
                             stdout=subprocess.PIPE, timeout=timeout, check=True)
        reply = json.loads(job.stdout)
        if not isinstance(reply, dict):
            raise OSError('connector-response')
        return reply
    except (subprocess.SubprocessError, ValueError, RuntimeError) as exc:
        raise OSError('connector-unavailable') from exc


class Stopped(Exception):
    pass


class Channel:
    def __init__(self, process, db):
        self.input = process.stdin
        self.commands = binlog.events(db, process.stdout)
        self.db = db

    def read(self):
        command = next(self.commands, None)
        if not self.db.running():
            raise Stopped()
        if not isinstance(command, dict):
            raise OSError('connector-response')
        return command

    def receive(self, *expected):
        command = self.read()
        if command.get('type') not in expected:
            raise OSError('connector-command')
        return command

    def reply(self, **payload):
        self.input.write(message(payload))
        self.input.flush()


@contextmanager
def worker(db, name, configuration):
    with subprocess.Popen([binlog.executable(name)], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        try:
            channel = Channel(process, db)
            channel.reply(**configuration)
            yield channel
            process.stdin.close()
            if process.wait(5):
                raise OSError('connector-exit')
        except Stopped:
            pass
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(5)
                except subprocess.TimeoutExpired:
                    process.kill()


def inbox(db):
    from .native_inbox import receive
    with worker(db, binlog.connector(), dict(mode='inbox')) as channel:
        receive(db, channel)


@contextmanager
def dispatch(db, target, job, from_queue):
    options = dict(mode='dispatch', channel=target['channel'], from_queue=bool(from_queue),
                   event=bool(job['event_id']), topic=bool(target['topic_arn']), queue=bool(target['queue_url']))
    with worker(db, binlog.connector(), options) as channel:
        transport = channel.read().get('transport')
        if transport not in ('cloudflare', 'aws', 'https'):
            raise OSError('connector-route')
        token = DISPATCH.set(channel)
        try:
            yield transport
        finally:
            DISPATCH.reset(token)
