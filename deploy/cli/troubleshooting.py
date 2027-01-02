import argparse
import errno
import http.client
import json
import subprocess
import sys
import zipfile
from pathlib import Path
from messages import language, msg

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
SETUP_ACTIONS = ("install", "doctor", "plan", "apply")
ENABLED = False


def configure(action, lang):
    global ENABLED
    language(lang)
    ENABLED = action in SETUP_ACTIONS


def guided(message, issue):
    if not ENABLED or not issue:
        return message
    return f"{message}\nhttps://duavia.eu/{msg('troubleshooting')}/{issue}/"


class CommandParser(argparse.ArgumentParser):
    def error(self, message):
        args = sys.argv[1:]
        if any(action in args for action in SETUP_ACTIONS):
            lang = None
            for i, value in enumerate(args):
                if value.startswith("--lang="):
                    lang = value.partition("=")[2]
                elif value == "--lang" and i + 1 < len(args):
                    lang = args[i + 1]
            configure("install", lang)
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
        with zipfile.ZipFile(sys.argv[0]) as package:
            issues = json.loads(package.read("installationErrors.json"))
        for issue, codes in issues.items():
            if code in codes or any(code.startswith(key) for key in codes if key.endswith("-")):
                return guided(message, issue)
    return guided(message, "setup-request" if status < 500 else "setup-offline")


def server_issue(error):
    detail = str(error)
    if detail.startswith("Node.js"):
        return "js-node"
    if detail.startswith("Java "):
        return "java-jdk-maven"
    if detail.startswith(("PHP-FPM", "pdo_mysql")):
        return "php-fpm"
    return "host-tools"


def exception_issue(error):
    if isinstance(error, subprocess.CalledProcessError):
        cmd = error.cmd
        tool = Path(cmd[0]).name
        if tool == "docker":
            detail = error.stderr or b""
            if detail:
                sys.stderr.buffer.write(detail)
            if b"declared as external, but could not be found" in detail:
                return "docker-network"
            if b"address already in use" in detail or b"port is already allocated" in detail:
                return "setup-port"
            if b"Cannot connect to the Docker daemon" in detail or b"docker.sock" in detail:
                return "docker-daemon"
            return "docker-build" if cmd[-1] == "pull" else "setup-offline"
        if tool == "systemctl":
            return "setup-offline"
        if len(cmd) >= 3 and cmd[1] == "-m":
            return {"venv": "python-venv", "pip": "native-build"}.get(cmd[2], "python-package")
        return {"node": "js-node", "java": "java-jdk-maven", "openssl": "host-tools"}.get(tool, "native-build")
    if isinstance(error, (http.client.HTTPException, ConnectionError, TimeoutError)):
        return "setup-offline"
    if isinstance(error, OSError):
        if error.errno == errno.ENOSPC:
            return "installer-space"
        if error.errno in (errno.EACCES, errno.EPERM, errno.EAGAIN, errno.EROFS, errno.ENOTDIR):
            return "installer-directory"
        if error.filename and Path(error.filename).name in ("server.crt", "cli"):
            return "setup-offline"
        return "installer-directory"
    return "setup-request"
