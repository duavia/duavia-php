import hashlib
import io
import os
import platform
import pwd
import re
import shlex
import shutil
import socket
import subprocess
import sys
import zipfile
from pathlib import Path
from messages import msg
from troubleshooting import GUIDES, guided, server_issue

ROOT = os.geteuid() == 0
DATA = Path(os.getenv("XDG_DATA_HOME", str(Path.home() / ".local/share")))
BASE = Path(os.getenv("DUAVIA_DIR", "/opt/duavia" if ROOT else str(DATA / "duavia"))).absolute()
STATE = BASE / "state"
MASTER = BASE / "master"
DEPLOY = BASE / "deployment"
VENV = BASE / "venv"
CLI = Path(sys.argv[0]).resolve()


def fail(key, details="", *, issue=None):
    message = msg(key) + (" · " + str(details) if details else "")
    raise SystemExit(guided(message, issue or GUIDES.get(key)))


def available(command):
    return shutil.which(command) is not None


def output(args):
    result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def identify():
    info = {}
    for file in (Path("/etc/os-release"), Path("/usr/lib/os-release")):
        if file.is_file():
            for line in file.read_text().splitlines():
                key, sep, value = line.partition("=")
                if sep and key in ("ID", "ID_LIKE", "PRETTY_NAME", "VERSION_ID"):
                    info[key] = " ".join(shlex.split(value))
            break
    host = info.get("PRETTY_NAME") or " ".join(platform.uname()[:3])
    machine = platform.machine().lower()
    aliases = {"x86_64": "amd64", "amd64": "amd64", "x64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
    arch = aliases.get(machine, machine)
    parent = next((p for p in (BASE, *BASE.parents) if p.is_dir()), Path("/"))
    free = shutil.disk_usage(parent).free
    print(host, info.get("ID_LIKE", info.get("ID", "")), platform.release(), arch, os.cpu_count(), "CPU")
    print(msg("space"), free // 2**20, "MiB", BASE)
    if available("docker"):
        docker = output(["docker", "info", "--format", "{{json .SecurityOptions}}"])
        compose = output(["docker", "compose", "version", "--short"])
    else:
        docker = compose = ""
    if not sys.platform.startswith("linux") or sys.version_info < (3, 8):
        fail("unsupported", "Linux · Python ≥ 3.8", issue="python-host")
    docker_issue = "docker-plugins" if not compose else "docker-daemon" if not docker else None
    return arch, free, docker_issue, "rootless" in docker


def requirements(requested, create=False):
    arch, free, docker_issue, rootless = identify()
    previous = DEPLOY.read_text().strip() if DEPLOY.is_file() else None
    if previous and requested and requested != previous:
        fail("mode", previous)
    mode = previous or requested or ("docker" if not docker_issue and not rootless and arch in ("amd64", "arm64") else "native")
    print(msg("mode"), mode)
    if mode not in ("docker", "native"):
        fail("unsupported", arch, issue="installer-state")
    if mode == "docker" and arch not in ("amd64", "arm64"):
        fail("unsupported", arch, issue="native-architecture")
    if mode == "docker" and docker_issue:
        fail("missing", "Docker + Docker Compose v2", issue=docker_issue)
    if mode == "docker" and rootless:
        fail("unsupported", "rootless Docker · duavia install --native", issue="docker-rootless")
    if mode == "native":
        python = os.getenv("DUAVIA_PYTHON", sys.executable)
        if not available(python) or not output([python, "-c", "import venv,ensurepip,sys; print(1) if sys.version_info >= (3,11) else None"]):
            fail("missing", "Python ≥ 3.11 · venv · ensurepip · DUAVIA_PYTHON", issue="python-venv")
        os.environ["PATH"] = os.environ.get("PATH", "") + ":/usr/sbin:/usr/local/sbin"
        if not available("nginx"):
            fail("missing", "nginx", issue="host-tools")
        from web_runtime import server_command
        try:
            server_command(os.environ["PATH"], VENV, STATE)
        except RuntimeError as error:
            fail("missing", error, issue=server_issue(error))
    if create:
        if not available("openssl"):
            fail("missing", "OpenSSL ≥ 1.1.1", issue="host-tools")
        if free < 1024**3:
            fail("space", "1 GiB")
        if not previous:
            with socket.socket() as sock:
                try:
                    sock.bind(("127.0.0.1", 8080))
                except OSError:
                    fail("busy", "127.0.0.1:8080", issue="setup-port")
    return mode, rootless


def service_id(value, path=None):
    try:
        number = int(value)
    except ValueError:
        number = 0
    if not 0 < number < 2**32 - 1:
        if path:
            fail("private", path, issue="installer-state")
        fail("private", "DUAVIA_UID / DUAVIA_GID")
    return number


def identity(mode):
    if not ROOT:
        return os.geteuid(), os.getegid()
    uid = service_id(os.getenv("DUAVIA_UID", "10001"))
    gid = service_id(os.getenv("DUAVIA_GID", str(uid)))
    if mode == "native" and "DUAVIA_UID" not in os.environ:
        try:
            pwd.getpwuid(uid)
        except KeyError:
            return uid, gid
        fail("private", "DUAVIA_UID / DUAVIA_GID")
    return uid, gid


def secure_base(mode, rootless):
    if not re.fullmatch(r"/[A-Za-z0-9._+/-]+", str(BASE)) or ".." in BASE.parts:
        fail("private", BASE)
    BASE.mkdir(parents=True, exist_ok=True, mode=0o700)
    for path in (BASE, STATE, MASTER, DEPLOY, VENV):
        if path.is_symlink() or path == BASE and path.stat().st_uid != os.geteuid():
            fail("private", path)
    BASE.chmod(0o711 if ROOT and mode == "native" else 0o700)
    uid, gid = identity(mode)
    STATE.mkdir(mode=0o700, exist_ok=True)
    STATE.chmod(0o700)
    if ROOT:
        os.chown(STATE, uid, gid)
    if mode == "docker":
        os.environ.update(DUAVIA_UID=str(uid), DUAVIA_GID=str(gid))
    return uid, gid


def store(path, content, owner=None, mode=0o600):
    import tempfile
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        handle.write(content if isinstance(content, bytes) else content.encode())
        os.fchmod(handle.fileno(), mode)
        if ROOT and owner:
            os.fchown(handle.fileno(), *owner)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(handle.name, path)


def package_entry(bundle, name, text=False):
    try:
        content = bundle.read(name)
        return content.decode() if text else content
    except (KeyError, UnicodeDecodeError):
        fail("missing", name, issue="python-package")


def wheel():
    with zipfile.ZipFile(CLI) as bundle:
        matches = [f for f in bundle.namelist() if re.fullmatch(r"duavia-[\w.+-]+\.whl", f)]
        if len(matches) != 1:
            fail("missing", "duavia.whl", issue="python-package")
        return matches[0], package_entry(bundle, matches[0])


def schemas(legacy=False):
    with zipfile.ZipFile(CLI) as archive:
        source = CLI if "duavia/sql/schema.sql" in archive.namelist() else io.BytesIO(wheel()[1])
    with zipfile.ZipFile(source) as package:
        parts = ("legacy",) if legacy else ("schema", "admin", "cdc", "business_logic", "reconciliation", "source_cdc")
        definitions = b"\n".join(package_entry(package, "duavia/sql/" + p + ".sql") for p in parts)
        tables = re.findall(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?\x60?(ixl_[a-z0-9_]+)", definitions.decode(), re.I)
        if not {"ixl_inbox", "ixl_outbox", "ixl_cdc_offsets", "ixl_cdc_history"} <= set(tables):
            fail("invalid", issue="python-package")
        return hashlib.md5(definitions).hexdigest(), tables if legacy else sorted(set(tables))
