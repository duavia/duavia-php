import contextlib
import getpass
import hmac
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from host import BASE, STATE, MASTER, available, fail, schemas, store
from messages import msg
from service import run, start, stop

FILES = ("config", "metadata", "admin.crt", "admin.key", "server.crt", "server.key", "install-source", "mysql-ca.pem", "openai")


def signature(path):
    digest = hmac.new(MASTER.read_bytes(), digestmod="md5")
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def authenticate(folder):
    manifest = folder / "manifest"
    if not hmac.compare_digest(signature(manifest), (folder / "signature").read_text()):
        fail("invalid")
    info = json.loads(manifest.read_text())
    if info["schema"] != schemas()[0] or not {"config", "tables.sql"} <= info["files"].keys():
        fail("invalid")
    for item, digest in info["files"].items():
        if item not in (*FILES, "tables.sql") or not hmac.compare_digest(signature(folder / item), digest):
            fail("invalid", item)
    return info


def credentials():
    return {"user": input(msg("user") + " > "), "password": getpass.getpass(msg("password") + " > ")}


@contextlib.contextmanager
def client(mode, restore=None):
    target = {}
    for field in ("host", "database"):
        target[field] = input(msg(field) + " > ")
        if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", target[field]):
            fail("missing", field)
    target["port"] = int(input("Port [3306] > ") or "3306")
    if restore and target != restore["target"]:
        fail("invalid", target["database"])
    auth = credentials()
    ca = Path(input(msg("ca") + " > ")).expanduser().resolve()
    if not ca.is_file():
        fail("missing", ca)
    program = "mysql" if restore else "mysqldump"
    with tempfile.TemporaryDirectory(dir=BASE) as folder:
        private = Path(folder)
        shutil.copyfile(ca, private / "ca.pem")
        prefix = []
        mount = private
        if mode == "docker":
            network = os.getenv("DUAVIA_NETWORK", "duavia_private")
            if (BASE / ".env").exists():
                for line in (BASE / ".env").read_text().splitlines():
                    if line.startswith("DUAVIA_NETWORK="):
                        network = line.partition("=")[2]
            mount = Path("/run/client")
            prefix = ["docker", "run", "--rm", "-i", "--network", network, "--add-host", "host.docker.internal:host-gateway",
                      "-v", str(private) + ":/run/client:ro,Z", "--entrypoint", program, "mysql:8.4"]
        elif not available(program):
            fail("missing", program + " 8.4")
        else:
            prefix = [program]
        values = {**auth, "host": target["host"], "port": str(target["port"]), "protocol": "TCP",
                  "ssl-mode": "VERIFY_IDENTITY", "ssl-ca": str(mount / "ca.pem")}
        options = "[client]\n" + "".join(k + "=" + json.dumps(v, ensure_ascii=False) + "\n" for k, v in values.items())
        store(private / "client.cnf", options)
        yield prefix + ["--defaults-file=" + str(mount / "client.cnf")], target


def backup(mode):
    spec, tables = schemas()
    destination = BASE / "backups"
    destination.mkdir(exist_ok=True, mode=0o700)
    folder = Path(tempfile.mkdtemp(dir=destination, prefix="duavia-"))
    with client(mode) as (command, target):
        args = ["--single-transaction", "--quick", "--hex-blob", "--triggers", "--no-tablespaces",
                "--set-gtid-purged=OFF", "--skip-lock-tables", "--default-character-set=utf8mb4"]
        with (folder / "tables.sql").open("xb") as sql:
            run(*command, *args, target["database"], *tables, stdout=sql)
    for name in FILES:
        source = STATE / name
        if source.is_file() and not source.is_symlink():
            store(folder / name, source.read_bytes())
    files = {f.name: signature(f) for f in folder.iterdir()}
    manifest = folder / "manifest"
    store(manifest, json.dumps(dict(target=target, schema=spec, files=files)))
    store(folder / "signature", signature(manifest))
    authenticate(folder)
    print(folder)
    return folder


def restore(mode, owner, folder):
    info = authenticate(folder)
    with client(mode, info) as (command, target):
        stop(mode)
        store(STATE / "paused", "1", owner)
        store(STATE / "reconcile", "1", owner)
        with (folder / "tables.sql").open("rb") as sql:
            run(*command, "--binary-mode", target["database"], stdin=sql)
        for name in FILES:
            if name in info["files"]:
                store(STATE / name, (folder / name).read_bytes(), owner)
            elif name == "openai":
                (STATE / name).unlink(missing_ok=True)
    start(mode, owner)
    print(msg("reconcile"))
