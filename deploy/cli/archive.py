import contextlib
import getpass
import hmac
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from host import BASE, STATE, MASTER, available, fail, schemas, store
from messages import msg
from service import run, start, stop, PYTHON, compose_command, native_options
from troubleshooting import guided

FILES = ("config", "metadata", "admin.crt", "admin.key", "server.crt", "server.key", "install-source", "mysql-ca.pem", "openai")


def signature(path):
    digest = hmac.new(MASTER.read_bytes(), digestmod="md5")
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def authenticate(folder, legacy):
    manifest = folder / "manifest"
    if not hmac.compare_digest(signature(manifest), (folder / "signature").read_text()):
        fail("invalid")
    info = json.loads(manifest.read_text())
    if info["schema"] != schemas(legacy)[0] or not {"config", "tables.sql"} <= info["files"].keys():
        fail("invalid")
    for item, digest in info["files"].items():
        if item not in (*FILES, "tables.sql") or not hmac.compare_digest(signature(folder / item), digest):
            fail("invalid", item)
    return info


def credentials():
    return {"user": input(msg("user") + " > "), "password": getpass.getpass(msg("password") + " > ")}


@contextlib.contextmanager
def client(mode, restore=None, legacy=False):
    target = {}
    for field in ("host", "database"):
        target[field] = input(msg(field) + " > ")
        if field == "host" and target[field].startswith("/"):
            path = target.pop(field)
            if not Path(path).is_socket():
                fail("missing", path, issue="mysql-connection")
            target["mysqlSocket"] = path
        elif not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", target[field]):
            fail("missing", field, issue="mysql-connection")
    socket = target.get("mysqlSocket")
    if not socket:
        try:
            target["port"] = int(input("Port [3306] > ") or "3306")
        except ValueError as error:
            raise SystemExit(guided(str(error), "mysql-connection")) from error
    if restore and target != restore["target"]:
        fail("invalid", target["database"])
    auth = credentials()
    certificate = "" if socket else input(msg("ca") + " > ")
    if legacy:
        ca = Path(certificate).expanduser().read_text() if certificate else None
        yield dict(auth=auth, ca=ca, target=target, restore=bool(restore)), target
        return
    ca = Path(certificate).expanduser().resolve()
    if not socket and not ca.is_file():
        fail("missing", ca, issue="setup-ca")
    program = "mysql" if restore else "mysqldump"
    with tempfile.TemporaryDirectory(dir=BASE) as folder:
        private = Path(folder)
        if not socket:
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
            transport = (["--network", "none", "-v", socket + ":/run/mysql.sock:ro"] if socket else
                         ["--network", network, "--add-host", "host.docker.internal:host-gateway"])
            prefix = ["docker", "run", "--rm", "-i", *transport, "-v", str(private) + ":/run/client:ro,Z",
                      "--entrypoint", program, "mysql:8.4"]
        elif not available(program):
            fail("missing", program + " 8.4", issue="host-tools")
        else:
            prefix = [program]
        if socket:
            values = {**auth, "socket": "/run/mysql.sock" if mode == "docker" else socket,
                      "protocol": "SOCKET", "ssl-mode": "DISABLED"}
        else:
            values = {**auth, "host": target["host"], "port": str(target["port"]), "protocol": "TCP",
                      "ssl-mode": "VERIFY_IDENTITY", "ssl-ca": str(mount / "ca.pem")}
        options = "[client]\n" + "".join(k + "=" + json.dumps(v, ensure_ascii=False) + "\n" for k, v in values.items())
        store(private / "client.cnf", options)
        yield prefix + ["--defaults-file=" + str(mount / "client.cnf")], target


def archive_legacy(mode, owner, request, sql):
    args = ["-I", "-B", "-m", "duavia.mysql_archive"]
    options = {}
    if mode == "docker":
        command = compose_command("run", "--rm", "--no-deps", "-T", "--pull", "never",
                                  "--entrypoint", "python", "duavia", *args)
    else:
        command = [str(PYTHON), *args]
        options = native_options(owner)
    target = subprocess.DEVNULL if request["restore"] else sql
    request["tables"] = schemas(True)[1]
    with subprocess.Popen(command, cwd=BASE, stdin=subprocess.PIPE, stdout=target, **options) as process:
        with process.stdin as stream:
            stream.write(json.dumps(request).encode() + b"\n")
            if request["restore"]:
                shutil.copyfileobj(sql, stream)
        if process.wait():
            fail("invalid", "tables.sql", issue="mysql-connection")


def backup(mode, owner, legacy):
    spec, tables = schemas(legacy)
    destination = BASE / "backups"
    destination.mkdir(exist_ok=True, mode=0o700)
    folder = Path(tempfile.mkdtemp(dir=destination, prefix="duavia-"))
    with client(mode, legacy=legacy) as (command, target):
        args = ["--single-transaction", "--quick", "--hex-blob", "--triggers", "--no-tablespaces",
                "--set-gtid-purged=OFF", "--skip-lock-tables", "--default-character-set=utf8mb4"]
        with (folder / "tables.sql").open("xb") as sql:
            if legacy:
                archive_legacy(mode, owner, command, sql)
            else:
                run(*command, *args, target["database"], *tables, stdout=sql)
    for name in FILES:
        source = STATE / name
        if source.is_file() and not source.is_symlink():
            store(folder / name, source.read_bytes())
    files = {f.name: signature(f) for f in folder.iterdir()}
    manifest = folder / "manifest"
    store(manifest, json.dumps(dict(target=target, schema=spec, files=files)))
    store(folder / "signature", signature(manifest))
    authenticate(folder, legacy)
    print(folder)
    return folder


def restore(mode, owner, folder, legacy):
    info = authenticate(folder, legacy)
    with client(mode, info, legacy) as (command, target):
        stop(mode)
        store(STATE / "paused", "1", owner)
        store(STATE / "reconcile", "1", owner)
        with (folder / "tables.sql").open("rb") as sql:
            if legacy:
                archive_legacy(mode, owner, command, sql)
            else:
                run(*command, "--binary-mode", target["database"], stdin=sql)
        for name in FILES:
            if name in info["files"]:
                store(STATE / name, (folder / name).read_bytes(), owner)
            elif name == "openai":
                (STATE / name).unlink(missing_ok=True)
    start(mode, owner)
    print(msg("reconcile"))
