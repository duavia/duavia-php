import argparse
import errno
import http.client
import json
import ssl
import subprocess
import sys
import zipfile
import zlib
from pathlib import Path
from messages import LANGUAGES, language, msg

GUIDES = {
    "interactive": "installer-terminal",
    "space": "installer-space",
    "private": "installer-directory",
    "mode": "installer-options",
    "rotation": "installer-key",
    "offline": "setup-offline",
    "invalid": "installer-key",
    "cancel": "installer-terminal",
}
SETUP_ACTIONS = ("install", "doctor", "plan", "apply", "upgrade")
PACKAGE_ERRORS = (zipfile.BadZipFile, zlib.error, ImportError)
ENABLED = False


def configure(action, lang):
    global ENABLED
    language(lang)
    ENABLED = action in SETUP_ACTIONS


def guide_url(issue):
    return f"https://duavia.eu/{msg('troubleshooting')}/{issue}/"


def guided(message, issue):
    if not ENABLED or not issue:
        return message
    return f"{message}\n{guide_url(issue)}"


def configure_arguments():
    args = sys.argv[1:]
    lang = None
    for i, value in enumerate(args):
        if value.startswith("--lang="):
            lang = value.partition("=")[2]
        elif value == "--lang" and i + 1 < len(args):
            lang = args[i + 1]
    action = next((arg for arg in args if arg in SETUP_ACTIONS), None)
    configure(action, lang if lang in LANGUAGES else None)


class CommandParser(argparse.ArgumentParser):
    def error(self, message):
        super().error(guided(message, "installer-options"))


def response_error(message, status):
    if not ENABLED:
        return message
    try:
        body = json.loads(message)
    except json.JSONDecodeError:
        body = None
    code = body.get("code") if isinstance(body, dict) else None
    if isinstance(code, str):
        try:
            with zipfile.ZipFile(sys.argv[0]) as package:
                issues = json.loads(package.read("installationErrors.json"))
            if not isinstance(issues, dict) or not issues:
                raise ValueError("installationErrors.json")
            for issue, codes in issues.items():
                if not isinstance(codes, list) or not all(isinstance(key, str) for key in codes):
                    raise ValueError("installationErrors.json")
                if code in codes or any(code.startswith(key) for key in codes if key.endswith("-")):
                    return guided(message, issue)
        except (KeyError, OSError, ValueError, zipfile.BadZipFile, zlib.error):
            return guided(f"{message}\n{msg('missing')} · installationErrors.json", "python-package")
    if status == 413:
        return guided(message, "setup-size")
    return guided(message, "setup-request" if status < 500 else "setup-offline")


def offline_issue(wait):
    default = "service-start" if wait else "setup-offline"
    if not ENABLED:
        return default
    from host import BASE, DEPLOY
    from service import CONTROL, UNIT, compose_command, systemd
    try:
        if DEPLOY.read_text().strip() == "docker":
            command = compose_command("logs", "--no-color", "--no-log-prefix", "--tail", "32", "duavia")
        elif systemd():
            command = ["journalctl", *CONTROL[1:], "-u", UNIT.name, "-o", "cat", "--no-pager", "-n", "32"]
        else:
            command = None
        if command:
            result = subprocess.run(command, cwd=BASE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5)
            if result.returncode:
                return default
            detail = result.stdout
        else:
            with (BASE / "service.log").open("rb") as log:
                log.seek(max(0, log.seek(0, 2) - 16384))
                detail = log.read()
    except (OSError, subprocess.TimeoutExpired):
        return default
    trace = detail.rpartition(b"Traceback (most recent call last):")[2]
    if b", in trusted_proxies" in trace and b"\nValueError:" in trace:
        return "service-address"
    return default


def server_issue(error):
    detail = str(error)
    if detail.startswith("Node.js"):
        return "js-node"
    if detail.startswith("Java "):
        return "java-jdk-maven"
    if detail.startswith(("PHP-FPM", "pdo_mysql")):
        return "php-fpm"
    return "host-tools"


def docker_issue(error):
    detail = error.stderr or b""
    if detail:
        sys.stderr.buffer.write(detail)
    detail = detail.lower()
    if b"declared as external, but could not be found" in detail:
        return "docker-network"
    if b"address already in use" in detail or b"port is already allocated" in detail:
        return "setup-port"
    if any(hint in detail for hint in (b"docker.sock", b"connect to the docker daemon",
                                      b"connect to the docker api", b"is the docker daemon running")):
        return "docker-daemon"
    if error.cmd[-1] == "pull" or any(hint in detail for hint in (
        b"no such image", b"pull access denied", b"manifest unknown", b"failed to resolve reference",
    )) or b"image" in detail and b"not found" in detail:
        return "docker-build"
    if "mysqldump" in error.cmd:
        return "mysql-connection"
    return "service-start"


def exception_issue(error, base):
    if isinstance(error, PACKAGE_ERRORS):
        return "python-package"
    if isinstance(error, subprocess.CalledProcessError):
        cmd = error.cmd
        tool = Path(cmd[0]).name
        if tool == "docker":
            return docker_issue(error)
        if tool == "systemctl":
            return "service-start"
        if tool == "mysqldump":
            return "mysql-connection"
        if len(cmd) >= 3 and cmd[1] == "-m":
            return {"venv": "python-venv", "pip": "native-build"}.get(cmd[2], "python-package")
        return {"node": "js-node", "java": "java-jdk-maven", "openssl": "host-tools"}.get(tool, "native-build")
    if isinstance(error, subprocess.SubprocessError):
        return "service-start"
    if isinstance(error, (ssl.SSLError, http.client.HTTPException, ConnectionError, TimeoutError)):
        return "setup-offline"
    if isinstance(error, OSError):
        if error.errno == errno.ENOSPC:
            return "installer-space"
        path = Path(error.filename) if error.filename else None
        if path in (base, base / "state", base / "venv") or error.errno == errno.ENOTDIR:
            return "installer-directory"
        name = path.name if path else ""
        if name in ("server.crt", "server.key", "cli"):
            return "setup-offline"
        if name == "master":
            return "installer-key"
        if name in ("config", "deployment", "connector", "pid"):
            return "installer-state"
        if name == "duavia.service":
            return "service-start"
        if name == "python":
            return "python-venv"
        return "installer-files"
    return "setup-request"
