import json
import re

from .admin_session import digest, random_id
from .db import Fault
from .shape import require

DEFAULTS = dict(max_attempts=8, connect_seconds=5, timeout_seconds=30, lease_seconds=90, retry_seconds=5,
                retry_cap_seconds=900, parallel_deliveries=8, replay_days=30, dedup_days=90, audit_days=365,
                backlog_high=10000, backlog_low=5000, api_requests_per_ip=0)


def affected(cur):
    if cur.rowcount != 1:
        raise Fault(409, "conflict")
    return {}


def scope(cur, actor, body):
    actor.require("Admin", True)
    tenant = body.get("tenant_id", "")
    key = body.get("scope_key", "")
    require(tenant != "default" and re.fullmatch(r"[A-Za-z0-9._:-]{1,96}", tenant)
            and key.strip() and len(key) <= 96, "scope")
    cur.execute("INSERT INTO ixl_scopes(scope_id,scope_key,tenant_id) VALUES(%s,%s,%s)", (tenant, key, tenant))
    cur.execute("INSERT INTO ixl_admin_roles(scope_id,admin_id,role) VALUES(%s,%s,'Admin')", (tenant, actor.admin))
    return {}


def renew_invite(cur, admin):
    invite = random_id()
    cur.execute("""UPDATE ixl_admins SET invite=%s,invite_until=UTC_TIMESTAMP(6)+INTERVAL 15 MINUTE
                   WHERE admin_id=%s AND status='pending'""", (digest(invite), admin))
    affected(cur)
    return dict(secret=invite)


def account(cur, actor, action, body):
    actor.require("Admin")
    login, role = body.get("login", ""), body.get("role")
    require(re.fullmatch(r"[a-zA-Z0-9._@+-]{1,128}", login), "login")
    cur.execute("SELECT scope_id FROM ixl_scopes WHERE scope_id=%s FOR UPDATE", (actor.scope,))
    if not cur.fetchone():
        raise Fault(404, "scope")
    cur.execute("SELECT admin_id,status FROM ixl_admins WHERE login=%s FOR UPDATE", (login,))
    user = cur.fetchone()
    admin = user["admin_id"] if user else random_id()
    if action in ("grant", "ungrant"):
        require(role in ("Admin", "Designer", "Operator", "Auditor"), "role")
    if action == "grant":
        result = {}
        if not user:
            invite = random_id()
            cur.execute("""INSERT INTO ixl_admins(admin_id,login,invite,invite_until,status)
                        VALUES(%s,%s,%s,UTC_TIMESTAMP(6)+INTERVAL 15 MINUTE,'pending')""",
                        (admin, login, digest(invite)))
            result = dict(secret=invite)
        elif user["status"] == "pending":
            cur.execute("SELECT role FROM ixl_admin_roles WHERE admin_id=%s LIMIT 1 FOR UPDATE", (admin,))
            if cur.fetchone():
                raise Fault(409, "account")
            result = renew_invite(cur, admin)
        elif user["status"] != "active":
            raise Fault(409, "account")
        cur.execute("INSERT INTO ixl_admin_roles(scope_id,admin_id,role) VALUES(%s,%s,%s)", (actor.scope, admin, role))
        return result
    cur.execute("SELECT role FROM ixl_admin_roles WHERE scope_id=%s AND admin_id=%s", (actor.scope, admin))
    if not cur.fetchall():
        raise Fault(404, "account")
    if action == "invite":
        return renew_invite(cur, admin)
    if action in ("enable", "disable"):
        actor.require("Admin", True)
        if action == "disable":
            cur.execute("SELECT scope_id FROM ixl_admin_roles WHERE admin_id=%s AND role='Admin' ORDER BY scope_id", (admin,))
            for record in cur.fetchall():
                cur.execute("SELECT scope_id FROM ixl_scopes WHERE scope_id=%s FOR UPDATE", (record["scope_id"],))
                cur.fetchone()
                cur.execute("""SELECT a.admin_id FROM ixl_admin_roles r JOIN ixl_admins a USING(admin_id)
                            WHERE r.scope_id=%s AND r.role='Admin' AND a.status='active' AND a.credential_id IS NOT NULL
                            AND a.admin_id<>%s LIMIT 1 FOR UPDATE""", (record["scope_id"], admin))
                if not cur.fetchone():
                    raise Fault(409, "lastAdmin")
        status = "active" if action == "enable" else "disabled"
        cur.execute("UPDATE ixl_admins SET status=%s WHERE admin_id=%s AND credential_id IS NOT NULL", (status, admin))
        affected(cur)
    if action == "ungrant":
        cur.execute("DELETE FROM ixl_admin_roles WHERE scope_id=%s AND admin_id=%s AND role=%s", (actor.scope, admin, role))
        affected(cur)
        if role == "Admin" and user["status"] == "active":
            cur.execute("""SELECT a.admin_id FROM ixl_admin_roles r JOIN ixl_admins a USING(admin_id)
                           WHERE r.scope_id=%s AND r.role='Admin' AND a.status='active' AND a.credential_id IS NOT NULL LIMIT 1 FOR UPDATE""",
                        (actor.scope,))
            if not cur.fetchone():
                raise Fault(409, "lastAdmin")
    cur.execute("DELETE FROM ixl_sessions WHERE admin_id=%s", (admin,))
    return {}


def preferences(cur, actor):
    cur.execute("SELECT view_key,settings FROM ixl_preferences WHERE scope_id=%s AND admin_id=%s",
                (actor.scope, actor.admin))
    return {row["view_key"]: json.loads(row["settings"]) for row in cur.fetchall()}


def prefer(cur, actor, body):
    key, values = body.get("view", ""), body.get("settings")
    require(re.fullmatch(r"[a-zA-Z]{1,64}", key) and isinstance(values, dict) and len(json.dumps(values)) <= 32000,
            "preferences")
    cur.execute("""INSERT INTO ixl_preferences(scope_id,admin_id,view_key,settings) VALUES(%s,%s,%s,%s) AS fresh
                   ON DUPLICATE KEY UPDATE settings=fresh.settings""", (actor.scope, actor.admin, key, json.dumps(values)))
    return {}


def settings(cur):
    cur.execute("SELECT setting_key,setting_value FROM ixl_settings")
    return {**DEFAULTS, **{r["setting_key"]: r["setting_value"] for r in cur.fetchall() if r["setting_key"] in DEFAULTS}}


def save_settings(cur, actor, body):
    actor.require("Admin", True)
    require(all(type(body.get(k)) is int and (0 if k == "api_requests_per_ip" else 1) <= body[k] <= 2147483647
                for k in DEFAULTS), "invalid")
    require(body["backlog_high"] > body["backlog_low"] and body["dedup_days"] >= max(90, body["replay_days"])
            and body["lease_seconds"] >= 60 + body["timeout_seconds"] and body["timeout_seconds"] <= 60
            and body["parallel_deliveries"] <= 32 and body["retry_seconds"] <= body["retry_cap_seconds"], "invalid")
    for key in DEFAULTS:
        cur.execute("""INSERT INTO ixl_settings(setting_key,setting_value) VALUES(%s,%s) AS fresh
                       ON DUPLICATE KEY UPDATE setting_value=fresh.setting_value""", (key, body[key]))
    return {}
