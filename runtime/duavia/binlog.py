import json
import os
import select
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from .db import HOME


def connector():
    selection = HOME / "connector"
    return selection.read_text().strip() if selection.exists() else "python"


def executable(name):
    if name not in ("c", "go"):
        raise ValueError("invalid-connector")
    path = Path(sys.executable).parent / ("duavia-cdc-" + name)
    if not os.access(path, os.X_OK):
        raise RuntimeError("missing-connector")
    return path


def events(db, stream):
    buffer = bytearray()
    fd = stream.fileno()
    while db.running():
        if not select.select([fd], [], [], 1)[0]:
            continue
        chunk = os.read(fd, 65536)
        if not chunk:
            raise RuntimeError("connector-eof")
        buffer.extend(chunk)
        offset = 0
        while (end := buffer.find(b"\n", offset)) >= 0:
            value = json.loads(buffer[offset:end])
            yield value
            offset = end + 1
        del buffer[:offset]
        if len(buffer) > 16 * 1024 * 1024:
            raise ValueError("connector-limit")


@contextmanager
def stream(db, name, file, pos):
    cfg = db.config
    request = dict(host=cfg["host"], port=int(cfg["port"]), database=cfg["database"],
                   user=cfg["cdc"]["user"], password=cfg["cdc"]["password"],
                   ca=cfg.get("mysqlCa") or "", serverId=int(cfg["serverId"]), file=file, pos=pos)
    with subprocess.Popen([executable(name)], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        try:
            process.stdin.write(json.dumps(request).encode() + b"\n")
            process.stdin.close()
            yield events(db, process.stdout)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(5)
                except subprocess.TimeoutExpired:
                    process.kill()
