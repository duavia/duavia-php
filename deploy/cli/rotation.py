import hashlib
import os
import secrets
import subprocess

from host import BASE, MASTER, STATE, fail, store
from service import PYTHON, compose_command, native_options, start, stop

PENDING = BASE / "rotation"


def sync_directory(path=BASE):
    handle = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)


def identifier(key):
    return hashlib.md5(key).hexdigest().encode("ascii")


def prepare(cli):
    current = MASTER.read_bytes()
    if len(current) != 32:
        fail("invalid", MASTER)
    if not PENDING.exists():
        status = cli("status")
        if not all(status.get(field) for field in ("configured", "paused", "exclusive", "mysql")):
            fail("required_pause")
        key = secrets.token_bytes(32)
        store(PENDING, identifier(current) + identifier(key) + key, mode=0o400)
    if not PENDING.is_file() or PENDING.stat().st_uid != os.geteuid() or PENDING.stat().st_mode & 0o077:
        fail("private", PENDING)
    data = PENDING.read_bytes()
    if len(data) != 96 or identifier(current) not in (data[:32], data[32:64]) or identifier(data[64:]) != data[32:64]:
        fail("invalid", PENDING)
    sync_directory()
    return data[64:]


def switch(mode, owner, key):
    args = ["-I", "-B", "-m", "duavia.rotate"]
    options = {}
    if mode == "docker":
        command = compose_command("run", "--rm", "--no-deps", "-T", "--pull", "never",
                                  "--entrypoint", "python", "duavia", *args)
    else:
        command = [str(PYTHON), *args]
        options = native_options(owner)
    with subprocess.Popen(command, cwd=BASE, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, **options) as worker:
        worker.stdin.write(key)
        worker.stdin.flush()
        if worker.stdout.readline(34).strip() != identifier(key):
            fail("rotation")
        if MASTER.read_bytes() != key:
            store(MASTER, key, owner, 0o400)
        sync_directory()
        if not secrets.compare_digest(MASTER.read_bytes(), key):
            fail("rotation")
        worker.stdin.write(b"1")
        worker.stdin.close()
        if worker.wait() != 0:
            fail("rotation")


def rotate(mode, owner, cli):
    key = prepare(cli)
    stop(mode, disable=True)
    store(STATE / "paused", "1", owner)
    sync_directory(STATE)
    switch(mode, owner, key)
    start(mode, owner, recreate=True)
    status = cli("status", wait=True)
    if not status.get("configured") or not status.get("paused"):
        fail("rotation")
    PENDING.unlink()
    sync_directory()
    return status
