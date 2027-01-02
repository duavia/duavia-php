import os
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from host import BASE, CLI, DEPLOY, MASTER, ROOT, STATE, VENV, available, fail, package_entry, service_id, store, wheel

UNIT = (Path("/etc/systemd/system") if ROOT else Path.home() / ".config/systemd/user") / "duavia.service"
CONTROL = ["systemctl"] + ([] if ROOT else ["--user"])
PID = BASE / "pid"
PYTHON = VENV / "bin/python"


def run(*cmd, **kwargs):
    return subprocess.run(cmd, check=True, **kwargs)


def compose_command(*args):
    return ["docker", "compose", "-f", str(BASE / "compose.yaml"), *args]


def compose(*args, **kwargs):
    if args[0] in ("up", "pull"):
        result = run(*compose_command(*args), cwd=BASE, stderr=subprocess.PIPE, **kwargs)
        sys.stderr.buffer.write(result.stderr)
        return result
    return run(*compose_command(*args), cwd=BASE, **kwargs)


def systemd():
    if not available("systemctl") or not Path("/run/systemd/system").is_dir():
        return False
    return subprocess.run(CONTROL + ["show-environment"], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode == 0


def binlog_dir():
    location = BASE / "mysql-binlog-dir"
    if location.exists():
        return location.read_text()
    return ""


def configure_binlog():
    value = os.getenv("DUAVIA_MYSQL_BINLOG_DIR") or binlog_dir()
    if not value:
        return ""
    directory = Path(value).resolve()
    if not directory.is_dir() or directory == Path("/") or not re.fullmatch(r"/[A-Za-z0-9._/-]+", str(directory)):
        fail("missing", "DUAVIA_MYSQL_BINLOG_DIR", issue="local-binlog")
    store(BASE / "mysql-binlog-dir", str(directory))
    return str(directory)


def prepare(mode, owner, upgrade=False):
    directory = configure_binlog()
    if mode == "docker":
        network = os.getenv("DUAVIA_NETWORK")
        if network:
            if not re.fullmatch(r"[a-zA-Z0-9._-]+", network):
                fail("missing", "DUAVIA_NETWORK", issue="docker-network")
            store(BASE / ".env", "DUAVIA_NETWORK=" + network + "\nDUAVIA_EXTERNAL_NETWORK=true\n")
        with zipfile.ZipFile(CLI) as package:
            compose_file = package_entry(package, "compose.yaml", text=True)
            if directory:
                compose_file = compose_file.replace("    environment:\n",
                    "    environment:\n      DUAVIA_MYSQL_BINLOG_DIR: /run/duavia-binlog\n", 1)
                compose_file = compose_file.replace("    volumes:\n",
                    f"    volumes:\n      - {directory}:/run/duavia-binlog:ro\n", 1)
            store(BASE / "compose.yaml", compose_file)
        if (upgrade or not DEPLOY.exists()) and "pull_policy: never" not in (BASE / "compose.yaml").read_text():
            compose("pull")
    elif not DEPLOY.exists() or upgrade:
        python = os.getenv("DUAVIA_PYTHON", sys.executable)
        previous = os.umask(0o022)
        try:
            run(python, "-m", "venv", str(VENV))
            name, content = wheel()
            with tempfile.TemporaryDirectory(dir=BASE) as folder:
                package = Path(folder) / name
                store(package, content)
                run(str(PYTHON), "-m", "pip", "install", "--prefer-binary", "--disable-pip-version-check",
                    "--force-reinstall", str(package))
        finally:
            os.umask(previous)
    if mode == "native" and systemd():
        UNIT.parent.mkdir(parents=True, exist_ok=True)
        if UNIT.exists() and ("WorkingDirectory=" + str(BASE) + "\n") not in UNIT.read_text():
            fail("private", UNIT, issue="service-start")
        user = f"User={owner[0]}\nGroup={owner[1]}" if ROOT else ""
        store(UNIT, f"""[Unit]
Description=Duavia
After=network-online.target
[Service]
Type=simple
{user}
WorkingDirectory={BASE}
Environment=DUAVIA_HOME={STATE}
Environment=DUAVIA_MASTER={MASTER}
Environment=DUAVIA_BIND=127.0.0.1
Environment=DUAVIA_MYSQL_BINLOG_DIR={directory}
Environment="PATH={os.environ['PATH']}"
ExecStart={PYTHON} -m duavia
Restart=on-failure
TimeoutStopSec=90
UMask=0077
NoNewPrivileges=true
[Install]
WantedBy={'multi-user.target' if ROOT else 'default.target'}
""", mode=0o644)
        run(*CONTROL, "daemon-reload")
    store(DEPLOY, mode)


def portable_pid():
    if not PID.exists():
        return None
    pid = service_id(PID.read_text(), PID)
    path = Path("/proc") / str(pid) / "cmdline"
    if not path.exists():
        return None
    if path.read_bytes().split(b"\0")[:3] != [os.fsencode(PYTHON), b"-m", b"duavia"]:
        fail("private", path, issue="installer-state")
    return pid


def native_options(owner):
    def drop():
        if ROOT:
            os.setgroups([])
            os.setgid(owner[1])
            os.setuid(owner[0])

    env = dict(os.environ, DUAVIA_MASTER=str(MASTER), DUAVIA_HOME=str(STATE), DUAVIA_BIND="127.0.0.1")
    env["DUAVIA_MYSQL_BINLOG_DIR"] = binlog_dir()
    return dict(env=env, preexec_fn=drop)


def start(mode, owner, recreate=False):
    if mode == "docker":
        compose("up", "-d", "--pull", "never", *(["--force-recreate"] if recreate else []))
    elif systemd():
        run(*CONTROL, "enable", "--now", UNIT.name)
    elif not portable_pid():
        with (BASE / "service.log").open("ab") as log:
            process = subprocess.Popen([str(PYTHON), "-m", "duavia"], cwd=BASE, stdin=subprocess.DEVNULL,
                                       stdout=log, stderr=log, start_new_session=True, **native_options(owner))
        store(PID, str(process.pid))
        return process


def stop(mode, remove=False, disable=False):
    if mode == "docker":
        compose("down" if remove else "stop")
    elif systemd():
        if remove or disable:
            run(*CONTROL, "disable", "--now", UNIT.name)
        else:
            run(*CONTROL, "stop", UNIT.name)
        if remove:
            UNIT.unlink()
            run(*CONTROL, "daemon-reload")
    else:
        pid = portable_pid()
        if pid:
            os.kill(pid, signal.SIGTERM)
            for _ in range(90):
                if not Path("/proc", str(pid)).exists():
                    break
                time.sleep(1)
            else:
                fail("busy", str(pid), issue="service-start")
        PID.unlink(missing_ok=True)
    if remove:
        DEPLOY.unlink()


def secrets_setup(owner):
    if not MASTER.is_file():
        if (STATE / "config").exists():
            fail("missing", MASTER, issue="installer-key")
        store(MASTER, secrets.token_bytes(32), owner, 0o400)
    if MASTER.stat().st_size != 32:
        fail("invalid", MASTER, issue="installer-state")
    if not (STATE / "cli").is_file():
        store(STATE / "cli", secrets.token_urlsafe(48), owner)
    if not (STATE / "server.crt").is_file():
        with tempfile.TemporaryDirectory(dir=BASE) as folder:
            cert, key = Path(folder) / "server.crt", Path(folder) / "server.key"
            run("openssl", "req", "-new", "-x509", "-nodes", "-days", "3650", "-newkey", "ec",
                "-pkeyopt", "ec_paramgen_curve:prime256v1", "-subj", "/CN=localhost", "-addext",
                "subjectAltName=DNS:localhost,IP:127.0.0.1", "-keyout", str(key), "-out", str(cert))
            store(STATE / "server.key", key.read_bytes(), owner)
            store(STATE / "server.crt", cert.read_bytes(), owner, 0o644)
