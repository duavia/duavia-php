package main

import (
	"database/sql"
	"errors"
	"github.com/go-sql-driver/mysql"
	"slices"
)

type admRequest struct {
	*Server
	db                  DB
	actor, body         M
	action, scope, user string
}

func (a admRequest) require(role string, global bool) {
	roles := apiStrings(a.actor["roles"])
	if global && a.scope != "default" || !slices.Contains(roles, "Admin") && !slices.Contains(roles, role) {
		fail(403, "permission")
	}
}

func admAffected(db DB, q string, args ...any) error {
	result, err := db.Exec(q, args...)
	if err != nil {
		return err
	}
	count, err := result.RowsAffected()
	if err != nil {
		return err
	}
	if count != 1 {
		return fault(409, "conflict")
	}
	return nil
}

func (s *Server) admin(actor M, action string, body M) (any, error) {
	a := admRequest{Server: s, db: s.SQL, actor: actor, body: body, action: action, scope: str(actor["scope"]), user: str(actor["admin"])}
	if a.scope == "" || a.user == "" || len(apiStrings(actor["roles"])) == 0 {
		return nil, fault(403, "permission")
	}
	switch action {
	case "preferences", "prefer":
		return a.preferences()
	case "settings":
		return admSettings(a.db)
	case "catalog":
		return a.catalogOptions()
	case "list":
		return a.list()
	case "attempts":
		return rows(a.db, `SELECT a.attempt_no,a.started_at,a.finished_at,a.status,a.http_status,a.error_code
        FROM ixl_delivery_attempts a JOIN ixl_deliveries d ON d.delivery_id=a.delivery_id
        WHERE d.scope_id=? AND d.delivery_id=? ORDER BY a.attempt_no DESC`, a.scope, body["delivery_id"])
	case "initialOptions", "restMappings", "restProfile", "businessList", "nativeCdcStatus", "reconciliationOptions", "reconciliationResults":
		a.require("Admin", action == "nativeCdcStatus")
		switch action {
		case "initialOptions":
			return a.exportOptions()
		case "restMappings", "restProfile":
			return a.restOptions()
		case "businessList":
			return a.businessList()
		case "nativeCdcStatus":
			return a.cdcStatus()
		default:
			return a.reconciliationRead()
		}
	}
	return a.save()
}

func (a admRequest) save() (any, error) {
	corr := token()
	var result any
	err := transaction(a.SQL, func(tx *sql.Tx) (err error) {
		defer func() {
			if value := recover(); value != nil {
				if known, ok := value.(*Fault); ok {
					err = known
				} else {
					panic(value)
				}
			}
		}()
		work := a
		work.db = tx
		work.authorize()
		before, err := work.snapshot(nil)
		if err != nil {
			return err
		}
		result, err = work.change()
		if err != nil {
			return err
		}
		after, err := work.snapshot(obj(result))
		if err != nil {
			return err
		}
		var changes any
		if jsonText(before) != jsonText(after) {
			changes = jsonText(M{"before": before, "after": after})
		}
		return work.audit("ok", corr, changes)
	})
	if err != nil {
		_ = a.audit("denied", corr, nil)
		var sqlError *mysql.MySQLError
		if errors.As(err, &sqlError) && sqlError.Number == 1062 {
			err = fault(409, "conflict")
		}
	}
	a.publish(a.scope)
	return result, err
}

func (a admRequest) authorize() {
	switch a.action {
	case "identity":
		a.require("Designer", false)
	case "abandon", "replay":
		a.require("Operator", false)
	case "pause", "resume", "reconcile":
		a.require("Operator", true)
	case "scope", "saveSettings", "enable", "disable", "nativeCdcSave":
		a.require("Admin", true)
	default:
		a.require("Admin", false)
	}
}

func (a admRequest) change() (any, error) {
	switch a.action {
	case "grant", "ungrant", "invite", "signout", "enable", "disable":
		return a.account()
	case "scope":
		return M{}, a.addScope()
	case "saveSettings":
		return M{}, a.saveSettings()
	case "pause", "resume", "reconcile":
		admCheck(a.body["confirmed"] == true, "confirm")
		return M{}, a.adminControl(a.action)
	case "connection":
		return a.connection()
	case "credential":
		return a.credential()
	case "permission":
		return M{}, a.permission()
	case "identity":
		return a.identity()
	case "connectionState", "revoke", "replay", "abandon":
		return M{}, a.operate()
	case "initialExport":
		return a.startExport()
	case "businessSave", "businessApprove", "businessReject":
		return M{}, a.businessChange()
	case "nativeCdcSave":
		return a.cdcSave()
	case "reconciliationStart":
		return a.reconciliationStart()
	}
	return nil, fault(404, "action")
}
