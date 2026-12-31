import contextlib
import re

from fastapi import APIRouter, Depends, Request, Response
from pymysql.err import IntegrityError

from . import admin_queries as views, admin_roles as roles, admin_integrations as links, admin_objects as objects, initial_export
from .admin_audit import resource, snapshot
from .admin_auth import router as auth
from .admin_session import actor, audit, logout, random_id
from .db import Db, Fault, get_db
from .events import publish
from . import profile_ngds, rest_mapping

router = APIRouter(prefix="/admin/service")
router.include_router(auth)


def change(cur, db, user, action, body):
    if action == "restMapping":
        return rest_mapping.save(cur, db, user, body)
    if action == "initialExport":
        return initial_export.start(cur, db, user, body)
    if action in ("credential", "permission", "identity", "connection"):
        return getattr(links, action)(cur, db, user, body)
    if action in ("revoke", "connectionState", "replay", "abandon"):
        return links.operate(cur, user, action, body)
    if action in ("grant", "ungrant", "invite", "signout", "enable", "disable"):
        return roles.account(cur, user, action, body)
    if action == "saveSettings":
        return roles.save_settings(cur, user, body)
    if action == "scope":
        return roles.scope(cur, user, body)
    if action == "objectState":
        return objects.object_state(cur, user, body)
    if action == "draft":
        return objects.draft(cur, user, body)
    if action in ("apply", "plan", "refreshSchema"):
        return objects.migration(cur, db, user, action, body)
    if action in ("pause", "resume", "reconcile"):
        return objects.control(db, user, action, body)
    raise Fault(404, "action")


def save(db, user, action, body):
    if not re.fullmatch(r"[A-Za-z]{1,48}", action):
        raise Fault(404, "action")
    correlation = random_id()
    label = resource(action, body)
    gate = objects.editor_lock if action in ("draft", "plan", "apply", "objectState", "refreshSchema") else contextlib.nullcontext()
    try:
        with gate, db.tx() as conn, conn.cursor() as cur:
            if action == "apply":
                conn.commit()
            before = snapshot(cur, db, user, action, body)
            result = change(cur, db, user, action, body)
            updated = {**body, **{k: result[k] for k in ("connection_id", "credential_id") if k in result}}
            after = snapshot(cur, db, user, action, updated)
            delta = dict(before=before, after=after) if before != after else None
            audit(cur, user.scope, user.login, action, label, "ok", correlation, delta)
    except Exception as error:
        with db.sql().cursor() as cur:
            audit(cur, user.scope, user.login, action, label, "denied", correlation)
        publish(user.scope)
        if isinstance(error, IntegrityError):
            raise Fault(409, "conflict") from None
        if isinstance(error, (KeyError, ValueError, TypeError, AttributeError)):
            raise Fault(422, "invalid") from None
        raise
    publish(user.scope)
    return result


@router.post("/{action}")
def console(action: str, request: Request, response: Response, body: dict, db: Db = Depends(get_db)):
    user = actor(db, request)
    with db.sql().cursor() as cur:
        if action == "logout":
            return logout(cur, request, response)
        if action == "preferences":
            return roles.preferences(cur, user)
        if action == "prefer":
            return roles.prefer(cur, user, body)
        if action == "list":
            return views.records(cur, user, body)
        if action == "restMappings":
            return rest_mapping.options(cur, db, user, body)
        if action == "restProfile":
            user.require("Admin")
            return profile_ngds.describe(body.get("schema"))
        if action == "initialOptions":
            return initial_export.options(cur, db, user)
        if action == "attempts":
            return views.attempts(cur, user, body)
        if action == "settings":
            return roles.settings(cur)
        if action == "catalog":
            return views.catalog(cur, user)
        if action == "designer":
            return objects.designer(cur, db, user, body)
    return save(db, user, action, body)
