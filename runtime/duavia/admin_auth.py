import json
import re
import threading
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request, Response
from webauthn import (generate_authentication_options, generate_registration_options, options_to_json,
                      verify_authentication_response, verify_registration_response)
from webauthn.helpers import base64url_to_bytes
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import AuthenticatorSelectionCriteria, ResidentKeyRequirement, UserVerificationRequirement

from .admin_session import COOKIE, digest, issue, origin, random_id, session
from .db import Db, Fault, get_db
from .events import publish

router = APIRouter()
tickets = {}
lock = threading.Lock()
login_pattern = re.compile(r"[a-zA-Z0-9._@+-]{1,128}")
uv = UserVerificationRequirement.REQUIRED


@router.post("/session")
def info(request: Request, db: Db = Depends(get_db)):
    return session(db, request)[0]


def verify_key(cur, login, key):
    value = digest(key)
    cur.execute("""SELECT admin_id FROM ixl_admins WHERE login=%s AND ((status='active' AND recovery=%s)
                   OR (status='pending' AND invite=%s AND invite_until>UTC_TIMESTAMP(6))) FOR UPDATE""",
                (login, value, value))
    row = cur.fetchone()
    if not row:
        raise Fault(401, "passkey")
    return row["admin_id"]


@router.post("/start")
def begin(request: Request, body: dict, db: Db = Depends(get_db)):
    origin(db, request)
    now = time.monotonic()
    ceremony = dict(expires=now+120, rp=urlsplit(db.config["adminOrigin"]).hostname, origin=db.config["adminOrigin"])
    if "login" in body:
        login = body["login"]
        if not isinstance(login, str) or not login_pattern.fullmatch(login):
            raise Fault(422, "login")
        with db.sql().cursor() as cur:
            cur.execute("SELECT admin_id FROM ixl_admins LIMIT 1")
            first = not cur.fetchone()
            admin = random_id() if first else verify_key(cur, login, body.get("key"))
        ceremony.update(admin=admin, login=login, first=first)
        options = generate_registration_options(
            rp_id=ceremony["rp"], rp_name="Duavia", user_id=admin.encode(), user_name=login, timeout=120000,
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.REQUIRED, user_verification=uv, require_resident_key=True))
    else:
        options = generate_authentication_options(rp_id=ceremony["rp"], user_verification=uv, timeout=120000)
    ceremony["challenge"] = options.challenge
    ticket = random_id()
    with lock:
        for stale in [k for k, v in tickets.items() if v["expires"] < now]:
            del tickets[stale]
        if len(tickets) >= 512:
            raise Fault(429, "busy")
        tickets[ticket] = ceremony
    return dict(ticket=ticket, options=json.dumps(dict(publicKey=json.loads(options_to_json(options)))))


def register(cur, ceremony, db, key, credential, verification):
    result = verify_registration_response(credential=credential, **verification)
    admin, login = ceremony["admin"], ceremony["login"]
    recovery = random_id()
    values = (result.credential_id, result.credential_public_key, result.sign_count, digest(recovery))
    if ceremony["first"]:
        cur.execute("SELECT scope_id FROM ixl_scopes WHERE scope_id='default' FOR UPDATE")
        if not cur.fetchone():
            raise Fault(409, "scope")
        cur.execute("SELECT admin_id FROM ixl_admins LIMIT 1 FOR UPDATE")
        if cur.fetchone():
            raise Fault(409, "account")
        cur.execute("""INSERT INTO ixl_admins(admin_id,login,credential_id,public_key,signature_count,status,recovery)
                       VALUES(%s,%s,%s,%s,%s,'active',%s)""", (admin, login, *values))
        cur.execute("INSERT INTO ixl_admin_roles(scope_id,admin_id,role) VALUES ('default',%s,'Admin')", (admin,))
        db.consume(key)
    else:
        if admin != verify_key(cur, login, key):
            raise Fault(401, "passkey")
        cur.execute("""UPDATE ixl_admins SET credential_id=%s,public_key=%s,signature_count=%s,status='active',
                       recovery=%s,invite=NULL,invite_until=NULL WHERE admin_id=%s""", (*values, admin))
        cur.execute("DELETE FROM ixl_sessions WHERE admin_id=%s", (admin,))
    return admin, login, recovery


def authenticate(cur, credential, verification):
    identifier = base64url_to_bytes(credential["id"])
    cur.execute("""SELECT admin_id,login,signature_count,public_key FROM ixl_admins WHERE credential_id=%s
                   AND status='active' FOR UPDATE""", (identifier,))
    account = cur.fetchone()
    if not account or base64url_to_bytes(credential["response"]["userHandle"]) != account["admin_id"].encode():
        raise Fault(401, "passkey")
    result = verify_authentication_response(credential=credential, credential_public_key=account["public_key"],
                                            credential_current_sign_count=account["signature_count"], **verification)
    cur.execute("UPDATE ixl_admins SET signature_count=%s WHERE admin_id=%s",
                (result.new_sign_count, account["admin_id"]))
    return account["admin_id"], account["login"], None


@router.post("/finish")
def finish(request: Request, response: Response, body: dict, db: Db = Depends(get_db)):
    origin(db, request)
    with lock:
        ceremony = tickets.pop(str(body.get("ticket")), None)
    if not ceremony or ceremony["expires"] < time.monotonic() or ceremony["origin"] != db.config["adminOrigin"]:
        raise Fault(401, "passkey")
    verification = dict(expected_rp_id=ceremony["rp"], expected_origin=ceremony["origin"],
                        expected_challenge=ceremony["challenge"], require_user_verification=True)
    with db.tx() as conn, conn.cursor() as cur:
        try:
            if "admin" in ceremony:
                result = register(cur, ceremony, db, body["key"], body["credential"], verification)
            else:
                result = authenticate(cur, body["credential"], verification)
        except (WebAuthnException, ValueError, TypeError, KeyError) as err:
            raise Fault(401, "passkey") from err
        admin, login, recovery = result
        scopes = issue(db, cur, admin, login, response, recovery, request.cookies.get(COOKIE))
    for scope in scopes:
        publish(scope)
    return dict(recovery=recovery) if recovery else {}
