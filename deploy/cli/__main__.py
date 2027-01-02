import fcntl
import hashlib
import http.client
import json
import os
import secrets
import ssl
import subprocess
import sys
import time
from pathlib import Path
from messages import LANGUAGES, msg
from troubleshooting import (PACKAGE_ERRORS, CommandParser, configure, configure_arguments, exception_issue,
                             guide_url, guided, offline_issue, response_error)

configure_arguments()
try:
    from archive import backup, credentials, restore
    from connector import OPTIONS, choose
    from host import BASE, STATE, DEPLOY, fail, requirements, secure_base, store
    from rotation import PENDING, rotate
    from service import prepare, secrets_setup, start, stop
except PACKAGE_ERRORS as error:
    raise SystemExit(guided(str(error), "python-package")) from error


def cli(action, payload=None, wait=False, process=None):
    context = ssl.create_default_context(cafile=str(STATE / "server.crt"))
    headers = {"Content-Type": "application/json", "Host": "localhost:8080",
               "X-Duavia-CLI": (STATE / "cli").read_text().strip()}
    deadline = time.monotonic() + (90 if wait else 0)
    while True:
        if process is not None and process.poll() is not None:
            fail("offline", issue=offline_issue(wait))
        conn = http.client.HTTPSConnection("127.0.0.1", 8080, context=context, timeout=180)
        try:
            conn.request("POST", "/setup/cli/" + action, json.dumps(payload or {}), headers)
            response = conn.getresponse()
            body = response.read()
            if response.status >= 400:
                if wait and response.status in (502, 503) and time.monotonic() < deadline:
                    time.sleep(1)
                    continue
                message = body.decode(errors="replace") or str(response.status)
                raise SystemExit(response_error(message, response.status))
            return json.loads(body or b"{}")
        except (ConnectionRefusedError, ConnectionResetError, http.client.RemoteDisconnected):
            if time.monotonic() >= deadline:
                fail("offline", issue=offline_issue(wait) if wait or action == "doctor" else "setup-offline")
            time.sleep(1)
        finally:
            conn.close()


def display(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def interactive():
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        fail("interactive")


def confirm(action):
    interactive()
    if input(f"{msg('confirm')} · {action} > ") != action:
        fail("cancel")


def install(mode, owner, connector):
    interactive()
    choose(connector, owner)
    secrets_setup(owner)
    prepare(mode, owner)
    token = None
    if not (STATE / "config").exists():
        token = secrets.token_urlsafe(32)
        store(STATE / "token", token, owner)
    status = cli("status", wait=True, process=start(mode, owner))
    der = ssl.PEM_cert_to_DER_cert((STATE / "server.crt").read_text())
    print(msg("fingerprint"), "MD5", hashlib.md5(der).digest().hex(":").upper())
    if token:
        print("https://localhost:8080/setup")
        print(msg("token"), token)
    else:
        pending = cli("enrollment") if status.get("exclusive") else {}
        if pending:
            print(pending["adminOrigin"] + "/admin")
            print(msg("token"), pending["enrollment"])
        else:
            display(status)


def operation(args, mode, owner):
    action = args.action
    if PENDING.is_symlink() or PENDING.exists() and action != "rotate-key":
        fail("rotation")
    if action == "rotate-key":
        print(msg("protect"))
        confirm(action)
        display(rotate(mode, owner, cli))
        return
    if action == "install":
        install(mode, owner, args.connector)
        return
    if action in ("plan", "apply"):
        auth = {}
        if cli("status").get("configured"):
            interactive()
            auth = credentials()
        display(cli("plan", auth))
        if action == "apply":
            confirm(action)
            display(cli("apply", auth))
    elif action == "uninstall":
        confirm(action)
        display(cli("uninstall", credentials()))
        stop(mode, remove=True)
    elif action in ("backup", "restore", "upgrade"):
        if action == "restore" and not args.path:
            fail("missing", "duavia restore <backup>")
        print(msg("stop"))
        confirm(action)
        status = cli("status")
        cli("pause")
        if action == "restore":
            restore(mode, owner, Path(args.path).resolve(), status.get("legacyMysql", False))
            return
        backup(mode, owner, status.get("legacyMysql", False))
        if action == "upgrade":
            stop(mode)
            prepare(mode, owner, upgrade=True)
            cli("status", wait=True, process=start(mode, owner))
            auth = credentials()
            display(cli("plan", auth))
            confirm("apply")
            display(cli("apply", auth))
        if not status.get("paused"):
            display(cli("resume"))
    elif action == "resume":
        start(mode, owner)
        cli("status", wait=True)
        display(cli(action))
    else:
        result = cli(action)
        display(result)
        if action == "doctor" and result.get("mysql") is False:
            print(guide_url("mysql-connection"), file=sys.stderr)


def main():
    os.umask(0o077)
    parser = CommandParser(prog="duavia")
    actions = ("install", "doctor", "plan", "apply", "status", "pause", "resume",
               "backup", "restore", "upgrade", "uninstall", "rotate-key")
    parser.add_argument("action", choices=actions)
    parser.add_argument("path", nargs="?")
    parser.add_argument("--lang", choices=LANGUAGES)
    parser.add_argument("--connector", choices=OPTIONS)
    modes = parser.add_mutually_exclusive_group()
    for mode in ("native", "docker"):
        modes.add_argument("--" + mode, action="store_const", const=mode, dest="mode")
    args = parser.parse_args()
    configure(args.action, args.lang)
    if args.connector and args.action != "install":
        parser.error("--connector: duavia install")
    if args.path and args.action != "restore":
        parser.error(args.path)
    if args.action == "doctor" and not DEPLOY.exists():
        requirements(args.mode, create=True)
        print("127.0.0.1:8080", BASE, "duavia install")
        return
    if args.action != "install" and not DEPLOY.exists():
        fail("missing", "duavia install", issue="installer-options")
    mode, rootless = requirements(args.mode, args.action == "install")
    owner = secure_base(mode, rootless)
    with (BASE / "lock").open("a") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise SystemExit(guided(str(error), "installer-lock")) from error
        operation(args, mode, owner)


try:
    main()
except EOFError:
    fail("interactive")
except (OSError, ValueError, subprocess.SubprocessError, http.client.HTTPException, *PACKAGE_ERRORS) as error:
    raise SystemExit(guided(str(error), exception_issue(error, BASE))) from error
