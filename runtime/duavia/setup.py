import json
import secrets
import ssl
import threading
import time
from fastapi import APIRouter, Depends, Request
import pymysql
from .access import Access
from .capture import Capture
from .db import Db, Fault, get_db, HOME
from .engine import Engine
from .install_checks import access_after_install, configuration, credentials, installation_lock, preflight
from .install_schema import Baseline
from .mysql_catalog import rows, execute
from .shape import require

router = APIRouter(prefix="/setup")
_guard = threading.RLock()
_pending = None


def clear(identifier):
    global _pending
    with _guard:
        if _pending and _pending["identifier"] == identifier:
            _pending = None


def remember(payload, plan):
    global _pending
    identifier = secrets.token_hex(16)
    _pending = {"input": payload, "plan": plan, "expires": time.monotonic() + 900, "identifier": identifier}
    expiry = threading.Timer(900, clear, args=(identifier,))
    expiry.daemon = True
    expiry.start()


def local(request, cli):
    host = request.headers.get("host", "")
    if host not in ("localhost:8080", "127.0.0.1:8080", "localhost", "127.0.0.1"):
        raise Fault(404, "not-found")
    origin = request.headers.get("origin")
    if cli:
        if origin:
            raise Fault(403, "invalid-origin")
    elif origin not in ("https://localhost:8080", "https://127.0.0.1:8080"):
        raise Fault(403, "invalid-origin")


def bootstrap(db, data):
    if db.ready() or not db.exists("token"):
        raise Fault(404, "not-found")
    token = data.get("token")
    if not isinstance(token, str) or not secrets.compare_digest(db.read("token").encode(), token.encode()):
        raise Fault(403, "invalid-token")
    if time.time() - (HOME / "token").stat().st_mtime > 900:
        raise Fault(403, "expired-token")
    db.config = configuration(data)


def enrollment(db):
    token = secrets.token_urlsafe(32)
    db.save("enrollment", db.seal(json.dumps(dict(token=token, expires=int(time.time()) + 900))))
    return {"configured": True, "enrollment": token, "adminOrigin": db.config["adminOrigin"]}


def initialize(db, data):
    execute(db.install(), """INSERT INTO ixl_scopes(scope_id,scope_key) VALUES('default','default')
                             ON DUPLICATE KEY UPDATE scope_key=scope_key""")
    access_after_install(db)
    capture = Capture(db)
    capture.initialize()
    db.set_metadata(Engine(db, Access(db)).discover())
    if db.ready():
        return {"configured": True}
    db.save("admin.crt", data["certificate"])
    db.save("admin.key", data["privateKey"])
    if db.config.get("mysqlCa"):
        db.save("mysql-ca.pem", db.config["mysqlCa"])
    result = enrollment(db)
    db.save("config", db.seal(json.dumps(db.config)))
    db.remove("token")
    return result


def migrate(db, action, data):
    if not db.ready():
        bootstrap(db, data)
    login = credentials(data.get("install") if not db.ready() else data)
    db.migration(login["user"], login["password"])
    with installation_lock(db):
        server = preflight(db)
        if action == "uninstall":
            db.pause(True)
            migration = Baseline(db, server, remove=True)
            Engine(db, Access(db)).uninstall()
            migration.run()
            return {"status": "uninstalled"}
        migration = Baseline(db, server)
        plan = migration.plan()
        if action == "doctor":
            return {"server": server, "pending": len(plan["ddl"])}
        if action == "plan":
            remember(data, plan)
            return plan
        if not _pending or time.monotonic() > _pending["expires"] or _pending["input"] != data or _pending["plan"] != plan:
            raise Fault(409, "plan-changed")
        clear(_pending["identifier"])
        if db.ready() and plan["ddl"] and not db.exists("paused"):
            raise Fault(409, "pause-required")
        migration.run()
        return initialize(db, data)


def dispatch(db, action, data):
    try:
        with _guard:
            return migrate(db, action, data)
    except (pymysql.MySQLError, ssl.SSLError, OSError) as exc:
        raise Fault(503, "database-unavailable") from exc
    except (KeyError, TypeError, ValueError) as malformed:
        raise Fault(422, "invalid-setup") from malformed
    finally:
        db.clear_migration()


@router.post("/{action}")
def setup(action: str, payload: dict, request: Request, db: Db = Depends(get_db)):
    local(request, False)
    with _guard:
        if db.ready() or action not in ("doctor", "plan", "apply"):
            raise Fault(404, "not-found")
        return dispatch(db, action, payload)


def status(db):
    result = db.status()
    if db.ready():
        try:
            sql = db.sql()
            result.update(mysql=True, database=db.config["database"])
            result["queues"] = {name: rows(sql, f"SELECT status,COUNT(*) AS total FROM ixl_{name} GROUP BY status")
                                for name in ("inbox", "deliveries", "exports", "ddl_steps")}
            result["position"] = rows(sql, "SELECT binlog_file,binlog_pos,blocked FROM ixl_cdc_offsets WHERE slot=1")
        except (pymysql.MySQLError, OSError):
            result.update(mysql=False, running=False)
    return result


@router.post("/cli/{action}")
def cli(action: str, payload: dict, request: Request, db: Db = Depends(get_db)):
    local(request, True)
    secret = request.headers.get("x-duavia-cli", "")
    if not db.exists("cli") or not secrets.compare_digest(db.read("cli").encode(), secret.encode()):
        raise Fault(403, "invalid-cli")
    if action == "status" or action == "doctor" and (db.ready() or not _pending):
        return status(db)
    if action == "enrollment" and db.ready() and db.exclusive():
        with db.tx() as conn:
            rows(conn, "SELECT scope_id FROM ixl_scopes WHERE scope_id='default' FOR UPDATE")
            if not rows(conn, "SELECT admin_id FROM ixl_admins LIMIT 1 FOR UPDATE"):
                return enrollment(db)
        return {}
    if action in ("pause", "resume"):
        db.pause(action == "pause")
        return status(db)
    if action not in ("doctor", "plan", "apply", "uninstall"):
        raise Fault(404, "not-found")
    if not db.ready():
        with _guard:
            if not _pending or time.monotonic() >= _pending["expires"] or action == "uninstall":
                raise Fault(409, "setup-required")
            payload = _pending["input"]
    return dispatch(db, action, payload)
