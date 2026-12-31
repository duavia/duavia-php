import hashlib
import json
import secrets
from dataclasses import dataclass

from .db import Fault

COOKIE = "__Host-duavia"


def random_id():
    return secrets.token_urlsafe(32)


def digest(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 256:
        raise Fault(401, "session")
    return hashlib.md5(value.encode()).digest()


@dataclass(frozen=True)
class Actor:
    admin: str
    scope: str
    login: str
    roles: frozenset[str]

    def require(self, role, global_access=False):
        if global_access and self.scope != "default" or not self.roles.intersection({"Admin", role}):
            raise Fault(403, "permission")


def origin(db, request):
    if not db.ready() or db.config["adminOrigin"] != request.headers.get("origin"):
        raise Fault(403, "origin")
    if not db.exclusive():
        raise Fault(503, "not-exclusive")


def audit(cur, scope, login, operation, resource, result="ok", correlation=None, changes=None):
    cur.execute("""INSERT INTO ixl_audit(scope_id,actor,operation,resource,result,correlation_id,changes)
                   VALUES(%s,%s,%s,%s,%s,%s,%s)""", (scope, login, operation, resource, result,
                correlation or random_id(), json.dumps(changes, default=str) if changes else None))


def issue(db, cur, admin, login, response, recovery, previous):
    cur.execute("SELECT DISTINCT scope_id FROM ixl_admin_roles WHERE admin_id=%s", (admin,))
    scopes = cur.fetchall()
    if not scopes:
        raise Fault(403, "permission")
    token = random_id()
    if previous:
        cur.execute("DELETE FROM ixl_sessions WHERE verifier=%s", (digest(previous),))
    cur.execute("DELETE FROM ixl_sessions WHERE expires_at<=UTC_TIMESTAMP(6)")
    cur.execute("""INSERT INTO ixl_sessions(verifier,admin_id,csrf,expires_at)
                   VALUES (%s,%s,%s,UTC_TIMESTAMP(6)+INTERVAL 30 MINUTE)""",
                (digest(token), admin, db.seal(random_id())))
    response.set_cookie(COOKIE, token, secure=True, httponly=True, samesite="strict", path="/")
    for item in scopes:
        audit(cur, item["scope_id"], login, "enroll" if recovery else "login", login)
    return [row["scope_id"] for row in scopes]


def session(db, request):
    origin(db, request)
    verifier = digest(request.cookies.get(COOKIE))
    with db.sql().cursor() as cur:
        cur.execute("""SELECT a.admin_id, a.login, s.csrf FROM ixl_sessions s JOIN ixl_admins a USING(admin_id)
                       WHERE s.verifier=%s AND s.expires_at>UTC_TIMESTAMP(6) AND a.status='active'""", (verifier,))
        row = cur.fetchone()
        if not row:
            raise Fault(401, "session")
        cur.execute("SELECT scope_id,role FROM ixl_admin_roles WHERE admin_id=%s ORDER BY scope_id", (row["admin_id"],))
        roles = list(cur.fetchall())
        if not roles:
            raise Fault(403, "permission")
        return dict(user=row["login"], roles=roles, csrf=db.open(row["csrf"])), row["admin_id"], verifier


def actor(db, request):
    info, admin, verifier = session(db, request)
    if not secrets.compare_digest(info["csrf"], request.headers.get("X-CSRF", "")):
        raise Fault(403, "csrf")
    scope = request.headers.get("X-Scope")
    roles = frozenset(row["role"] for row in info["roles"] if row["scope_id"] == scope)
    if not roles:
        raise Fault(403, "permission")
    with db.sql().cursor() as cur:
        cur.execute("""UPDATE ixl_sessions SET expires_at=UTC_TIMESTAMP(6)+INTERVAL 30 MINUTE
                       WHERE verifier=%s AND expires_at>UTC_TIMESTAMP(6)""", (verifier,))
        if cur.rowcount != 1:
            raise Fault(401, "session")
    return Actor(admin, scope, info["user"], roles)


def logout(cur, request, response):
    cur.execute("DELETE FROM ixl_sessions WHERE verifier=%s", (digest(request.cookies.get(COOKIE)),))
    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict", path="/")
    return {}
