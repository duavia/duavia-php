package main

import (
	"crypto/md5"
	"slices"
	"strings"
	"unicode/utf8"
)

func (a admRequest) addScope() error {
	tenant, key := admText(a.body["tenant_id"]), admText(a.body["scope_key"])
	admCheck(tenant != "default" && admMatches("[a-zA-Z0-9._:-]{1,96}", tenant) && strings.TrimSpace(key) != "" &&
		utf8.RuneCountInString(key) <= 96, "scope")
	if err := exec(a.db, "INSERT INTO ixl_scopes(scope_id,scope_key,tenant_id) VALUES(?,?,?)", tenant, key, tenant); err != nil {
		return err
	}
	return exec(a.db, "INSERT INTO ixl_admin_roles(scope_id,admin_id,role) VALUES(?,?,'Admin')", tenant, a.user)
}

func admNewInvite(db DB, id string) (M, error) {
	code := token()
	digest := md5.Sum([]byte(code))
	err := admAffected(db, `UPDATE ixl_admins SET invite=?,invite_until=UTC_TIMESTAMP(6)+INTERVAL 15 MINUTE
        WHERE admin_id=? AND status='pending'`, digest[:], id)
	return M{"secret": code}, err
}

func admOtherAdmin(db DB, scope, id string) error {
	found, err := one(db, `SELECT a.admin_id FROM ixl_admin_roles r JOIN ixl_admins a USING(admin_id)
        WHERE r.scope_id=? AND r.role='Admin' AND a.status='active' AND a.credential_id IS NOT NULL
        AND a.admin_id<>? LIMIT 1 FOR UPDATE`, scope, id)
	if err != nil {
		return err
	}
	if found == nil {
		return fault(409, "lastAdmin")
	}
	return nil
}

func (a admRequest) account() (M, error) {
	login, role := admText(a.body["login"]), admText(a.body["role"])
	admCheck(admMatches("[a-zA-Z0-9._@+-]{1,128}", login), "login")
	if a.action == "grant" || a.action == "ungrant" {
		admCheck(slices.Contains([]string{"Admin", "Designer", "Operator", "Auditor"}, role), "role")
	}
	scope, err := one(a.db, "SELECT scope_id FROM ixl_scopes WHERE scope_id=? FOR UPDATE", a.scope)
	if err != nil {
		return nil, err
	}
	if scope == nil {
		return nil, fault(404, "scope")
	}
	user, err := one(a.db, "SELECT admin_id,status FROM ixl_admins WHERE login=? FOR UPDATE", login)
	if err != nil {
		return nil, err
	}
	id := str(user["admin_id"])
	if a.action == "grant" {
		reply := M{}
		if user == nil {
			id = token()
			if err = exec(a.db, "INSERT INTO ixl_admins(admin_id,login,status) VALUES(?,?,'pending')", id, login); err != nil {
				return nil, err
			}
		} else if user["status"] == "pending" {
			grant, err := one(a.db, "SELECT role FROM ixl_admin_roles WHERE admin_id=? LIMIT 1 FOR UPDATE", id)
			if err != nil {
				return nil, err
			}
			if grant != nil {
				return nil, fault(409, "account")
			}
		} else if user["status"] != "active" {
			return nil, fault(409, "account")
		}
		if user["status"] != "active" {
			reply, err = admNewInvite(a.db, id)
			if err != nil {
				return nil, err
			}
		}
		err = exec(a.db, "INSERT INTO ixl_admin_roles(scope_id,admin_id,role) VALUES(?,?,?)", a.scope, id, role)
		return reply, err
	}
	exists, err := one(a.db, "SELECT role FROM ixl_admin_roles WHERE scope_id=? AND admin_id=? LIMIT 1 FOR UPDATE", a.scope, id)
	if err != nil {
		return nil, err
	}
	if exists == nil {
		return nil, fault(404, "account")
	}
	switch a.action {
	case "invite":
		return admNewInvite(a.db, id)
	case "enable", "disable":
		state := "active"
		if a.action == "disable" {
			state = "disabled"
			scopes, err := rows(a.db, "SELECT scope_id FROM ixl_admin_roles WHERE admin_id=? AND role='Admin' ORDER BY scope_id FOR UPDATE", id)
			if err != nil {
				return nil, err
			}
			for _, item := range scopes {
				active := str(item["scope_id"])
				if _, err = one(a.db, "SELECT scope_id FROM ixl_scopes WHERE scope_id=? FOR UPDATE", active); err != nil {
					return nil, err
				}
				if err = admOtherAdmin(a.db, active, id); err != nil {
					return nil, err
				}
			}
		}
		err = admAffected(a.db, "UPDATE ixl_admins SET status=? WHERE admin_id=? AND credential_id IS NOT NULL", state, id)
	case "ungrant":
		err = admAffected(a.db, "DELETE FROM ixl_admin_roles WHERE scope_id=? AND admin_id=? AND role=?", a.scope, id, role)
		if err == nil && role == "Admin" && user["status"] == "active" {
			err = admOtherAdmin(a.db, a.scope, id)
		}
	}
	if err != nil {
		return nil, err
	}
	return M{}, exec(a.db, "DELETE FROM ixl_sessions WHERE admin_id=?", id)
}
